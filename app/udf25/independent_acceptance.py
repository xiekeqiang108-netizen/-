"""R08D: owner-frozen acceptance criteria and host-computed STATIC evidence.
Never imports or runs candidate code. No business acceptance, deployment or closure.
"""
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources
from ..project_import import canonical
from .workspace import inventory, sha, ALLOWED
from .snapshot_records import PrimarySnapshot, validate
from .iteration_history import history_for
from .remediation_control import state, active_epoch, current_task
from .route_guards import _legacy_guard, _map_error

router = APIRouter(prefix='/api/project-inspection/projects')
PATH = '/{pid}/remediation-tasks/{issue}/independent-acceptance'
PLAN = 'import.acceptance_plan_r08d'
RESULT = 'import.acceptance_static_r08d'
MAX_RECORDS = 25

class FrozenPlan(Base):
    __tablename__ = 'acceptance_plan_r08d'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    issue: Mapped[str] = mapped_column(String(64), primary_key=True)
    binding: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class StaticEvidence(Base):
    __tablename__ = 'acceptance_static_r08d'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    issue: Mapped[str] = mapped_column(String(64), primary_key=True)
    binding: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)

class Case(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    requirement: str = Field(min_length=1,max_length=500)
    kind: Literal['file_exists','file_absent','file_sha256','python_syntax','baseline_unchanged','business_test']
    path: str | None = Field(default=None,max_length=300)
    expected_sha256: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def valid(self):
        if not self.requirement.strip(): raise ValueError('验收需求不能为空')
        if self.kind=='business_test':
            if self.path is not None or self.expected_sha256 is not None: raise ValueError('业务用例不接受文件参数')
        else:
            p=self.path or ''; parts=p.split('/')
            if not p or '\\' in p or ':' in p or any(x in ('','.','..') or x.startswith('.') or x.endswith((' ','.')) or re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',x,re.I) for x in parts) or PurePosixPath(p).suffix.lower() not in ALLOWED:
                raise ValueError('无效验收路径')
            if self.kind=='python_syntax' and not p.endswith('.py'): raise ValueError('仅 Python 文件支持语法检查')
            if (self.kind=='file_sha256')!=(self.expected_sha256 is not None): raise ValueError('SHA-256 参数与用例类型不匹配')
        return self

class PlanRequest(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    cases: list[Case] = Field(min_length=2,max_length=12)
    @model_validator(mode='after')
    def valid(self):
        if len({x.id.casefold() for x in self.cases})!=len(self.cases): raise ValueError('重复用例 ID')
        if not any(x.kind=='business_test' for x in self.cases) or not any(x.kind!='business_test' for x in self.cases): raise ValueError('至少一项静态及一项独立业务验收用例')
        return self

class PlanSave(PlanRequest):
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: Literal[True]

class EvidenceSave(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: Literal[True]


def digest(payload): return sha(canonical(payload).encode())
def audit_target(pid,issue,binding): return f'{pid}:{issue}:{binding}'
def audits(db,action,target):
    return db.scalars(select(AuditLog.detail).where(AuditLog.action==action,AuditLog.target==target).order_by(AuditLog.id)).all()


def load_plan(db,pid,issue,binding,baseline):
    row=db.get(FrozenPlan,(pid,issue,binding)); target=audit_target(pid,issue,binding)
    trail=audits(db,PLAN,target)
    if row is None:
        if trail: raise ValueError('验收标准记录缺失')
        return None
    p=json.loads(row.payload)
    if not isinstance(p,dict) or row.payload!=canonical(p) or row.fingerprint!=digest(p) or trail!=[row.fingerprint]: raise ValueError('验收标准完整性异常')
    if set(p)!={'protocol','project_id','issue','binding','baseline','epoch','cases'} or p['protocol']!='r08d-plan-v1' or (p['project_id'],p['issue'],p['binding'],p['baseline'])!=(pid,issue,binding,baseline) or type(p['epoch']) is not int or p['epoch']<0: raise ValueError('验收标准绑定异常')
    PlanRequest.model_validate({'cases':p['cases']})
    return p


def static_checks(blob,cases,base):
    files=inventory(blob); result=[]
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for c in cases:
            k=c['kind']; p=c['path']; actual=files.get(p)
            status='not_run'; reason='independent_business_test_required'
            if k!='business_test':
                ok=False
                if k=='file_exists': ok=actual is not None
                elif k=='file_absent': ok=actual is None
                elif k=='file_sha256': ok=actual==c['expected_sha256']
                elif k=='baseline_unchanged': ok=actual is not None and actual==base.get(p)
                elif k=='python_syntax' and actual is not None:
                    info=z.getinfo(p)
                    if info.file_size<=65536:
                        try: compile(z.read(p).decode('utf-8'),p,'exec',dont_inherit=True);ok=True
                        except (SyntaxError,UnicodeError,ValueError,RecursionError,OverflowError): pass
                    else:
                        result.append(dict(id=c['id'],kind=k,outcome='not_run',reason='syntax_size_limit',file_sha256=actual));continue
                status='pass' if ok else 'fail'; reason='static_predicate_satisfied' if ok else 'static_predicate_not_satisfied'
            result.append(dict(id=c['id'],kind=k,outcome=status,reason=reason,file_sha256=actual))
    return result


def current_snapshot(db,pid,issue,binding,baseline):
    _,history,_=history_for(db,pid,issue,binding,baseline)
    rows=db.scalars(select(PrimarySnapshot).where(PrimarySnapshot.project_id==pid,PrimarySnapshot.task==issue,PrimarySnapshot.binding==binding)).all()
    for r in rows: validate(r,baseline)
    rev=history[-1]['revision'] if history else (rows[0].revision if len(rows)==1 else None)
    return next((r for r in rows if r.revision==rev),None)


def report(plan,original,row,epoch):
    base=inventory(original); before=static_checks(original,plan['cases'],base); after=static_checks(row.snapshot,plan['cases'],base)
    changes=[dict(id=a['id'],before=b['outcome'],after=a['outcome']) for b,a in zip(before,after)]
    return dict(protocol='r08d-static-evidence-v1',plan_fingerprint=digest(plan),project_id=plan['project_id'],issue=plan['issue'],binding=plan['binding'],baseline=plan['baseline'],revision=row.revision,epoch=epoch,baseline_results=before,candidate_results=after,comparison=changes,independent_business_verified=False,acceptance_allowed=False,delivery_allowed=False,closed=False)


def load_results(db,pid,issue,binding,baseline,plan,original,current_epoch):
    rows=db.scalars(select(StaticEvidence).where(StaticEvidence.project_id==pid,StaticEvidence.issue==issue,StaticEvidence.binding==binding)).all()
    trail=audits(db,RESULT,audit_target(pid,issue,binding))
    if len(rows)>MAX_RECORDS or sorted(trail)!=sorted(r.fingerprint for r in rows): raise ValueError('验收证据历史不完整')
    result=[]
    for r in rows:
        p=json.loads(r.payload)
        if not isinstance(p,dict) or plan is None or r.payload!=canonical(p) or r.fingerprint!=digest(p) or type(p.get('epoch')) is not int or not plan['epoch']<=p['epoch']<=current_epoch: raise ValueError('验收证据指纹异常')
        snap=db.get(PrimarySnapshot,(pid,issue,binding,p.get('revision')));validate(snap,baseline)
        if p!=report(plan,original,snap,p['epoch']): raise ValueError('验收证据复核失败')
        result.append(dict(p,fingerprint=r.fingerprint))
    return result


def operation(pid,issue,mode,req=None):
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            binding,baseline=current_task(db,pid,issue,src)
            control=state(db,pid,issue);epoch=control['epoch'];target=audit_target(pid,issue,binding)
            plan=load_plan(db,pid,issue,binding,baseline)
            records=load_results(db,pid,issue,binding,baseline,plan,src[1],epoch)
            flags=dict(execution_allowed=False,independent_business_verified=False,acceptance_allowed=False,delivery_allowed=False,closed=False)
            if mode in ('plan-preview','plan-save'):
                active_epoch(db,pid,issue)
                if plan is not None: raise ValueError('当前任务验收标准已冻结，不允许覆盖')
                cases=[x.model_dump() for x in req.cases]
                base_files=inventory(src[1])
                if any(c['kind']=='baseline_unchanged' and c['path'] not in base_files for c in cases): raise ValueError('基线保留用例引用不存在的文件')
                p=dict(protocol='r08d-plan-v1',project_id=pid,issue=issue,binding=binding,baseline=baseline,epoch=epoch,cases=cases);fp=digest(p)
                if mode=='plan-save':
                    if req.fingerprint!=fp: raise ValueError('验收标准审批失效')
                    db.add(FrozenPlan(project_id=pid,issue=issue,binding=binding,payload=canonical(p),fingerprint=fp));db.add(AuditLog(action=PLAN,target=target,detail=fp));db.commit()
                return dict(plan=p,fingerprint=fp,saved=mode=='plan-save',**flags)
            head=current_snapshot(db,pid,issue,binding,baseline); revision=head.revision if head else None
            if mode=='status':
                return dict(plan=plan,plan_fingerprint=digest(plan) if plan else None,head=revision,paused=control['paused'],epoch=epoch,records=[dict(r,current=not control['paused'] and r['revision']==revision and r['epoch']==epoch) for r in records],blockers=['independent_business_test_not_verified']+(['no_frozen_plan'] if not plan else [])+(['missing_or_ambiguous_candidate'] if head is None else [])+(['paused'] if control['paused'] else []),**flags)
            active_epoch(db,pid,issue)
            if plan is None or head is None: raise ValueError('缺少冻结验收标准或唯一当前候选版本')
            p=report(plan,src[1],head,epoch);fp=digest(p)
            exists=any(r['fingerprint']==fp for r in records)
            if mode=='evidence-save':
                if req.fingerprint!=fp or exists or len(records)>=MAX_RECORDS: raise ValueError('验收证据审批失效、重复或已达上限')
                db.add(StaticEvidence(project_id=pid,issue=issue,binding=binding,fingerprint=fp,payload=canonical(p)));db.add(AuditLog(action=RESULT,target=target,detail=fp));db.commit()
            return dict(report=p,fingerprint=fp,saved=mode=='evidence-save' or exists,**flags)
    except Exception as exc: _map_error(exc)

@router.get(PATH)
def status(pid:int,issue:str): return operation(pid,issue,'status')
@router.post(PATH+'/plan-preview')
def plan_preview(pid:int,issue:str,req:PlanRequest): return operation(pid,issue,'plan-preview',req)
@router.post(PATH+'/plan')
def plan_save(pid:int,issue:str,req:PlanSave): return operation(pid,issue,'plan-save',req)
@router.get(PATH+'/evidence-preview')
def evidence_preview(pid:int,issue:str): return operation(pid,issue,'evidence-preview')
@router.post(PATH+'/evidence')
def evidence_save(pid:int,issue:str,req:EvidenceSave): return operation(pid,issue,'evidence-save',req)

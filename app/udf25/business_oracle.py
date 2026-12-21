"""R12C: owner-frozen CLI examples, external exact combined-output oracle.
No candidate tests, expected answers or judge code mounted in the container.
No production approval, semantic coverage claim, model dispatch or host execution.
"""
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ForeignKey, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..interview import Interview
from ..project_import import canonical
from . import new_project_draft as nd, cumulative_test as ct
from .workspace import sha, HEX

router=APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/business-oracle')
ACTION='new_project.business_oracle_frozen_r12c'
KIND='owner_frozen_cli_exact_combined_output_v1'

class Contract(Base):
    __tablename__='new_project_business_oracle_r12c'
    project_id: Mapped[int]=mapped_column(ForeignKey('projects.id'),primary_key=True)
    interview_id: Mapped[int]=mapped_column(ForeignKey('interviews_v33.id'),primary_key=True)
    payload: Mapped[str]=mapped_column(Text)
    fingerprint: Mapped[str]=mapped_column(Text)

class Case(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    id: str=Field(pattern=r'^[A-Za-z0-9_-]{1,32}$')
    requirement: str=Field(min_length=1,max_length=300)
    args: list[str]=Field(max_length=8)
    expected_output: str=Field(max_length=4096)
    @model_validator(mode='after')
    def safe(self):
        if not self.requirement.strip() or any(not a or len(a)>128 or not a.isascii() or not a.isprintable() for a in self.args):
            raise ValueError('仅允许少量普通 ASCII 参数及非空需求说明')
        if len(self.expected_output.encode('utf-8'))>4096: raise ValueError('预期输出字节超限')
        return self

class Spec(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    cases:list[Case]=Field(min_length=1,max_length=8)
    @model_validator(mode='after')
    def unique(self):
        if len({c.id for c in self.cases})!=len(self.cases) or len({tuple(c.args) for c in self.cases})!=len(self.cases):
            raise ValueError('用例编号和输入必须唯一')
        return self

class Save(Spec):
    fingerprint:nd.Hash
    confirmed:Literal[True]


def load(db,pid,iid):
    row=db.get(Contract,(pid,iid))
    trails=list(db.scalars(select(AuditLog.detail).where(AuditLog.action==ACTION,AuditLog.target==f'{pid}:{iid}')))
    if row is None:
        if trails: raise ct.bad('独立验收方案历史缺失')
        return None
    p=json.loads(row.payload)
    if (canonical(p)!=row.payload or nd.digest(p)!=row.fingerprint or trails!=[row.fingerprint]
        or p['protocol']!=KIND or (p['project_id'],p['interview_id'])!=(pid,iid) or not HEX.fullmatch(p['requirement_hash'])):
        raise ct.bad('独立验收方案完整性异常')
    spec=Spec.model_validate({'cases':p['cases']})
    if [c.model_dump() for c in spec.cases]!=p['cases']: raise ct.bad('独立用例结构异常')
    return p


def binding(db,pid,iid,requirement_hash,case_id):
    p=load(db,pid,iid)
    if not p or p['requirement_hash']!=requirement_hash: raise ct.bad('请先冻结当前批准需求的独立用例')
    case=next((c for c in p['cases'] if c['id']==case_id),None)
    if case is None: raise ct.bad('未找到冻结用例')
    expected=case['expected_output'].encode('utf-8')
    return dict(spec=nd.digest(p),case_id=case_id,args=case['args'],expected_sha256=sha(expected),expected_bytes=len(expected))


def policy(image,oracle):
    # Args are after a fixed script; no shell or arbitrary command is permitted.
    return {**ct.auth.isolation_policy(image),'argv':['python','-B','-E','-s','/workspace/main.py',*oracle['args']]}


def compare(oracle,result):
    observed=result.get('full_output')
    if observed is not None:
        if (set(observed)!={'sha256','bytes'} or not HEX.fullmatch(observed['sha256']) or type(observed['bytes']) is not int or not 0<=observed['bytes']<=1048576):
            raise ct.bad('完整输出证据异常')
    state=result['state']
    outcome='inconclusive'
    if result['cleanup_confirmed'] and state in ('exit_zero_unverified','test_exit_nonzero') and observed is not None:
        outcome='pass' if result['exit_code']==0 and observed=={'sha256':oracle['expected_sha256'],'bytes':oracle['expected_bytes']} else 'fail'
    return dict(case_id=oracle['case_id'],spec=oracle['spec'],outcome=outcome,scope='exact_combined_output_only',production_acceptance=False)


def change(pid,iid,req,save=False):
    ct._legacy_guard()
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row,_=nd.requirement(db,pid,iid)
        if load(db,pid,iid) is not None: raise ct.bad('独立方案已冻结，不允许覆盖或削弱；需求变更须重新批准')
        p=dict(protocol=KIND,project_id=pid,interview_id=iid,requirement_hash=row.fingerprint,cases=[c.model_dump() for c in req.cases])
        fp=nd.digest(p)
        if save:
            if req.fingerprint!=fp: raise ct.bad('独立方案审批失效')
            db.add(Contract(project_id=pid,interview_id=iid,payload=canonical(p),fingerprint=fp))
            db.add(AuditLog(action=ACTION,target=f'{pid}:{iid}',detail=fp));db.commit()
        return dict(spec=p,fingerprint=fp,saved=save,**ct.FLAGS)

@router.post('/preview')
@ct.guarded
def preview(pid:int,iid:int,req:Spec): return change(pid,iid,req)

@router.post('/freeze')
@ct.guarded
def freeze(pid:int,iid:int,req:Save): return change(pid,iid,req,True)

@router.get('')
@ct.guarded
def status(pid:int,iid:int):
    # Recheck ownership, frozen plan, current scope and all records in one snapshot.
    try: source=ct.source_snapshot(pid,iid)
    except Exception: source=None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(Interview,iid)
        if not row or row.project_id!=pid: raise HTTPException(404,'需求不存在')
        spec=load(db,pid,iid)
        if spec is None: return dict(spec=None,comparisons=[],case_count=0,per_image=[],**ct.FLAGS)
        scope=None
        if source:
            try: scope,_=ct.current(db,pid,iid,source)
            except Exception: pass
        ordered=[]
        for row,ev in ct.all_rows(db):
            if row.project_id!=pid or row.interview_id!=iid: continue
            p=ev[0]['plan'];result=ev[-1].get('result')
            if 'oracle' not in p or not result: continue
            v=ct.view(row,ev,scope==p['scope'])
            ids=list(db.scalars(select(AuditLog.id).where(AuditLog.action==ct.ACTION,AuditLog.target==v['id'],AuditLog.detail==nd.digest(ev[:3]))))
            if len(ids)!=1: raise ct.bad('测试顺序审计异常')
            ordered.append((ids[0],v))
        groups={}
        for _,v in sorted(ordered,key=lambda x:x[0]):
            p=v['plan'];groups.setdefault((p['oracle']['case_id'],p['policy']['image_id']),{})[p['revision']]=v
        comparisons=[]
        for (case,image),versions in sorted(groups.items()):
            rows=list(versions.values());cur=next((v for v in rows if v['current_version_verified']),None)
            # Only compare latest observations of different revisions with same image and spec.
            previous=next((v for v in reversed(rows) if cur and v['plan']['revision']!=cur['plan']['revision']),None)
            outcome=lambda v:v['result']['oracle_result']['outcome'] if v else 'not_run'
            old,new=outcome(previous),outcome(cur)
            comparisons.append(dict(case_id=case,image_id=image,current_revision=cur['plan']['revision'] if cur else None,
                previous_revision=previous['plan']['revision'] if previous else None,current=new,previous=old,
                change='improved' if (old,new)==('fail','pass') else 'regressed' if (old,new)==('pass','fail') else 'unchanged' if old==new and old in ('pass','fail') else 'not_comparable'))
        case_ids=[c['id'] for c in spec['cases']]
        per_image=[]
        for image in sorted({c['image_id'] for c in comparisons}):
            by_case={c['case_id']:c['current'] for c in comparisons if c['image_id']==image}
            outcomes={case:by_case.get(case,'not_run') for case in case_ids}
            counts={k:list(outcomes.values()).count(k) for k in ('pass','fail','inconclusive','not_run')}
            per_image.append(dict(image_id=image,case_outcomes=outcomes,counts=counts))
        return dict(spec=spec,fingerprint=nd.digest(spec),comparisons=comparisons,case_count=len(case_ids),
                    per_image=per_image,requirement_coverage_verified=False,**ct.FLAGS)

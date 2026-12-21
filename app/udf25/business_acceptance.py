"""R08E: frozen external test instructions, owner attestations, review-only export.
External evidence is NOT authenticated or executed here. Never authorizes production.
"""
import io
import json
import zipfile
from typing import Literal
from fastapi import APIRouter, Response, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources
from ..project_import import canonical
from .independent_acceptance import (load_plan, load_results, current_snapshot, digest, audits, audit_target)
from .remediation_control import current_task, state, active_epoch, no_unresolved
from .snapshot_records import PrimarySnapshot, validate
from .workspace import inventory, sha
from .route_guards import _legacy_guard, _map_error

router=APIRouter(prefix='/api/project-inspection/projects')
PATH='/{pid}/remediation-tasks/{issue}/business-acceptance'
SPEC='import.business_spec_r08e'; ATTEST='import.business_attestation_r08e'; EXPORT='import.business_review_export_r08e'
FLAGS=dict(independent_business_verified=False,acceptance_allowed=False,delivery_allowed=False,production_ready=False,closed=False,execution_allowed=False)

class BusinessRecord(Base):
    __tablename__='business_acceptance_r08e'
    project_id: Mapped[int]=mapped_column(ForeignKey('projects.id'),primary_key=True)
    issue: Mapped[str]=mapped_column(String(64),primary_key=True)
    binding: Mapped[str]=mapped_column(String(64),primary_key=True)
    kind: Mapped[str]=mapped_column(String(16),primary_key=True)
    fingerprint: Mapped[str]=mapped_column(String(64),primary_key=True)
    payload: Mapped[str]=mapped_column(Text)

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
class Instruction(Strict):
    id:str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    procedure:str=Field(min_length=1,max_length=800)
    expected:str=Field(min_length=1,max_length=500)
    @model_validator(mode='after')
    def check(self):
        if not self.procedure.strip() or not self.expected.strip(): raise ValueError('测试步骤和预期结果不能为空')
        return self
class Spec(Strict):
    cases:list[Instruction]=Field(min_length=1,max_length=11)
class SpecSave(Spec):
    fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    confirmed:Literal[True]
class Outcome(Strict):
    id:str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    baseline:Literal['pass','fail','not_run']
    candidate:Literal['pass','fail','not_run']
    evidence_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
class Attestation(Strict):
    environment:str=Field(min_length=1,max_length=160)
    outcomes:list[Outcome]=Field(min_length=1,max_length=11)
    @model_validator(mode='after')
    def check(self):
        if not self.environment.strip(): raise ValueError('测试环境不能为空')
        return self
class AttestSave(Attestation):
    fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    confirmed:Literal[True]
class Confirm(Strict):
    fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    confirmed:Literal[True]

def exact_ids(plan,items):
    ids=[c['id'] for c in plan['cases'] if c['kind']=='business_test']
    if sorted(ids)!=sorted(c['id'] for c in items): raise ValueError('必须逐项覆盖全部冻结业务用例，不允许重复或额外用例')

def records(db,pid,issue,binding,baseline,plan,epoch,static):
    rows=db.scalars(select(BusinessRecord).where(BusinessRecord.project_id==pid,BusinessRecord.issue==issue,BusinessRecord.binding==binding)).all()
    target=audit_target(pid,issue,binding); result={k:[] for k in ('spec','attest')}
    if len(rows)>26: raise ValueError('业务验收记录超限')
    for k,event in [('spec',SPEC),('attest',ATTEST)]:
        if sorted(audits(db,event,target))!=sorted(r.fingerprint for r in rows if r.kind==k): raise ValueError('业务验收历史记录缺失')
    for r in rows:
        p=json.loads(r.payload)
        if r.kind not in result or not isinstance(p,dict) or r.payload!=canonical(p) or digest(p)!=r.fingerprint or plan is None or p.get('plan')!=digest(plan) or (p.get('project_id'),p.get('issue'),p.get('binding'),p.get('baseline'))!=(pid,issue,binding,baseline) or type(p.get('epoch')) is not int or not plan['epoch']<=p['epoch']<=epoch: raise ValueError('业务验收记录完整性异常')
        result[r.kind].append(p)
    if len(result['spec'])>1 or len(result['attest'])>25: raise ValueError('业务验收记录冲突')
    spec=result['spec'][0] if result['spec'] else None
    if spec:
        if spec.get('protocol')!='r08e-spec-v1': raise ValueError('业务方案协议错误')
        s=Spec.model_validate({'cases':spec['cases']});exact_ids(plan,[x.model_dump() for x in s.cases])
    for p in result['attest']:
        if not spec or p.get('protocol')!='r08e-owner-attestation-v1' or p.get('spec')!=digest(spec) or p['epoch']<spec['epoch']: raise ValueError('业务证据绑定异常')
        a=Attestation.model_validate({'environment':p['environment'],'outcomes':p['outcomes']});exact_ids(plan,[x.model_dump() for x in a.outcomes])
        snap=db.get(PrimarySnapshot,(pid,issue,binding,p.get('revision')));validate(snap,baseline)
        if not any(r['fingerprint']==p.get('static') and r['revision']==snap.revision and r['epoch']==p['epoch'] for r in static): raise ValueError('关联静态证据缺失')
    return spec,result['attest']

def register(db,pid,issue,binding,kind,event,p):
    fp=digest(p);db.add(BusinessRecord(project_id=pid,issue=issue,binding=binding,kind=kind,fingerprint=fp,payload=canonical(p)));db.add(AuditLog(action=event,target=audit_target(pid,issue,binding),detail=fp));db.commit()

def package(plan,spec,static,attest,head,approval):
    manifest=dict(protocol='r08e-review-package-v1',candidate_sha256=head.revision,plan_sha256=digest(plan),spec_sha256=digest(spec),static_sha256=static['fingerprint'],attestation_sha256=digest(attest),approval=approval,review_only=True,**FLAGS)
    dependencies={p:h for p,h in inventory(head.snapshot).items() if p.rsplit('/',1)[-1].lower() in ('requirements.txt','pyproject.toml','poetry.lock','uv.lock','pipfile','pipfile.lock','package.json','package-lock.json','dockerfile','environment.yml')}
    files={'candidate.zip':head.snapshot,'manifest.json':canonical(manifest).encode(),'frozen_plan.json':canonical(plan).encode(),'external_test_spec.json':canonical(spec).encode(),'static_evidence.json':canonical(static).encode(),'owner_attestation.json':canonical(attest).encode(),'dependency_inventory.json':canonical(dependencies).encode(),'README_REVIEW_ONLY.txt':('仅供人工复核，不是正式交付。外部证据仅为所有者声明及文件哈希，未认证、未执行、未核验业务结果。候选ZIP为筛选源码，不保证独立安装。依赖清单仅为文件指纹。不要在生产环境运行。\n').encode()}
    files['SHA256SUMS.txt']=''.join(f'{sha(v)}  {k}\n' for k,v in sorted(files.items())).encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for k,v in sorted(files.items()):
            i=zipfile.ZipInfo(k);i.compress_type=zipfile.ZIP_DEFLATED;z.writestr(i,v)
    return out.getvalue()

def operation(pid,issue,mode,req=None):
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'));binding,baseline=current_task(db,pid,issue,src);control=state(db,pid,issue);epoch=control['epoch']
            plan=load_plan(db,pid,issue,binding,baseline);static=load_results(db,pid,issue,binding,baseline,plan,src[1],epoch)
            spec,history=records(db,pid,issue,binding,baseline,plan,epoch,static)
            head=current_snapshot(db,pid,issue,binding,baseline);revision=head.revision if head else None
            current=[r for r in static if r['revision']==revision and r['epoch']==epoch]
            relevant=[p for p in history if p['revision']==revision and p['epoch']==epoch]
            # Multiple conflicting external attestations are never silently selected.
            ready=bool(not control['paused'] and len(current)==1 and len(relevant)==1 and all(c['outcome']=='pass' for c in current[0]['candidate_results'] if c['kind']!='business_test') and all(c['candidate']=='pass' for c in relevant[0]['outcomes']))
            if mode=='status':
                unresolved=False
                if ready:
                    try: no_unresolved(db,pid,issue)
                    except HTTPException as exc:
                        if exc.status_code!=409: raise
                        ready=False;unresolved=True
                return dict(spec=spec,head=revision,epoch=epoch,paused=control['paused'],attestations=[dict(p,fingerprint=digest(p),current=p in relevant and not control['paused']) for p in history],review_package_preconditions_met=ready,unresolved_or_incomplete_history=unresolved,external_evidence_verified=False,**FLAGS)
            active_epoch(db,pid,issue)
            if plan is None: raise ValueError('请先冻结R08D验收标准')
            common=dict(project_id=pid,issue=issue,binding=binding,baseline=baseline,plan=digest(plan),epoch=epoch)
            if mode.startswith('spec-'):
                if spec is not None: raise ValueError('独立测试方案已冻结')
                cases=[x.model_dump() for x in req.cases];exact_ids(plan,cases)
                p=dict(protocol='r08e-spec-v1',cases=cases,**common);fp=digest(p)
                if mode=='spec-save':
                    if req.fingerprint!=fp: raise ValueError('测试方案审批失效')
                    register(db,pid,issue,binding,'spec',SPEC,p)
                return dict(spec=p,fingerprint=fp,saved=mode=='spec-save',**FLAGS)
            if not spec or head is None or len(current)!=1: raise ValueError('需要冻结业务方案、唯一当前候选及已登记的当前静态证据')
            no_unresolved(db,pid,issue)
            if mode.startswith('attest-'):
                if relevant or len(history)>=25: raise ValueError('当前候选和审批代次已登记或达到历史上限')
                outcomes=[x.model_dump() for x in req.outcomes];exact_ids(plan,outcomes)
                p=dict(protocol='r08e-owner-attestation-v1',spec=digest(spec),static=current[0]['fingerprint'],revision=revision,environment=req.environment,outcomes=outcomes,**common);fp=digest(p)
                if mode=='attest-save':
                    if req.fingerprint!=fp: raise ValueError('人工结果审批失效')
                    register(db,pid,issue,binding,'attest',ATTEST,p)
                return dict(attestation=p,fingerprint=fp,saved=mode=='attest-save',external_evidence_verified=False,**FLAGS)
            if not ready: raise ValueError('审查包前置条件不满足：静态检查和人工业务声明必须全部通过')
            p=dict(protocol='r08e-review-export-v1',spec=digest(spec),static=current[0]['fingerprint'],attestation=digest(relevant[0]),revision=revision,**common);fp=digest(p)
            if mode=='export-preview': return dict(review=p,fingerprint=fp,review_only=True,**FLAGS)
            if mode=='export':
                if req.fingerprint!=fp: raise ValueError('审查包审批失效')
                data=package(plan,spec,current[0],relevant[0],head,fp)
                db.add(AuditLog(action=EXPORT,target=audit_target(pid,issue,binding),detail=fp+':'+sha(data)));db.commit()
                return Response(data,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="udf-review-only.zip"','Cache-Control':'no-store'})
            raise ValueError('未知操作')
    except Exception as exc: _map_error(exc)

@router.get(PATH)
def status(pid:int,issue:str): return operation(pid,issue,'status')
@router.post(PATH+'/spec-preview')
def spec_preview(pid:int,issue:str,req:Spec): return operation(pid,issue,'spec-preview',req)
@router.post(PATH+'/spec')
def spec_save(pid:int,issue:str,req:SpecSave): return operation(pid,issue,'spec-save',req)
@router.post(PATH+'/attest-preview')
def attest_preview(pid:int,issue:str,req:Attestation): return operation(pid,issue,'attest-preview',req)
@router.post(PATH+'/attest')
def attest_save(pid:int,issue:str,req:AttestSave): return operation(pid,issue,'attest-save',req)
@router.get(PATH+'/export-preview')
def export_preview(pid:int,issue:str): return operation(pid,issue,'export-preview')
@router.post(PATH+'/export')
def export(pid:int,issue:str,req:Confirm): return operation(pid,issue,'export',req)

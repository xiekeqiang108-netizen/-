"""R12D project-private reviewed outcome observations, never model credit or acceptance."""
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..interview import Interview
from ..models import AuditLog
from ..project_import import canonical
from . import business_oracle as bo, cumulative_test as ct, revision_merge as rm, new_project_draft as nd, integration_review as ir

router=APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/review-experiences')
APPROVED='new_project.review_experience_approved_r12d'
WITHDRAWN='new_project.review_experience_withdrawn_r12d'
FLAGS=dict(project_private=True,automatic_reuse=False,root_cause_verified=False,model_credit_verified=False,**ct.FLAGS)

class Experience(Base):
    __tablename__='new_project_review_experience_r12d'
    id: Mapped[str]=mapped_column(Text,primary_key=True)
    project_id: Mapped[int]=mapped_column(ForeignKey('projects.id'),index=True)
    interview_id: Mapped[int]=mapped_column(ForeignKey('interviews_v33.id'),index=True)
    payload: Mapped[str]=mapped_column(Text)
    fingerprint: Mapped[str]=mapped_column(Text)

class Preview(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    image_id:str=Field(pattern=r'^sha256:[0-9a-f]{64}$')

class Approve(Preview):
    fingerprint:nd.Hash
    confirmed:Literal[True]


def owner(db,pid,iid):
    i=db.get(Interview,iid)
    if not i or i.project_id!=pid: raise HTTPException(404,'需求不存在')


def audit(db,action,ident):
    return list(db.scalars(select(AuditLog).where(AuditLog.action==action,AuditLog.target==ident).order_by(AuditLog.id)))


def identity(p):
    return nd.digest([p[k] for k in ('project_id','interview_id','parent','revision','image_id','spec')])


def stored(db,pid,iid):
    prefix=f'{pid}:{iid}:'
    rows=list(db.scalars(select(Experience).where(Experience.project_id==pid,Experience.interview_id==iid)))
    trails=list(db.scalars(select(AuditLog).where(AuditLog.action==APPROVED,AuditLog.target.startswith(prefix,autoescape=True))))
    revoked=list(db.scalars(select(AuditLog).where(AuditLog.action==WITHDRAWN,AuditLog.target.startswith(prefix,autoescape=True))))
    if len(trails)!=len(rows) or {a.target for a in trails}!={prefix+r.id for r in rows} or any(a.target not in {t.target for t in trails} for a in revoked):
        raise ct.bad('经验历史缺失')
    out=[]
    for r in rows:
        p=json.loads(r.payload);target=prefix+r.id
        a=audit(db,APPROVED,target);w=audit(db,WITHDRAWN,target)
        if (canonical(p)!=r.payload or nd.digest(p)!=r.fingerprint or r.id!=identity(p)
            or (p['project_id'],p['interview_id'])!=(pid,iid) or [x.detail for x in a]!=[r.fingerprint]
            or [x.detail for x in w] not in ([],[r.fingerprint]) or (w and w[0].id<=a[0].id)):
            raise ct.bad('经验记录完整性异常')
        out.append(dict(id=r.id,fingerprint=r.fingerprint,observation=p,withdrawn=bool(w)))
    return sorted(out,key=lambda x:x['id'])


def derive(db,pid,iid,source,image):
    owner(db,pid,iid);ct.ensure_idle(db)
    scope,_=ct.current(db,pid,iid,source)
    h,src=source;original,_,req,_=ir.source(db,pid,iid,True)
    _,entries,_,_,_=rm.history(db,pid,iid,original,src[1],h)
    if not entries: raise ct.bad('需要相邻累计版本')
    entry=entries[-1];parent,revision=entry['parent_revision'],entry['revision']
    if revision!=scope['revision']: raise ct.bad('版本已改变')
    merge_audit=list(db.scalars(select(AuditLog.id).where(AuditLog.action==rm.ACTION,AuditLog.target==f'{pid}:{iid}',AuditLog.detail==nd.digest(entry))))
    if len(merge_audit)!=1: raise ct.bad('合并审计异常')
    boundary=merge_audit[0];spec=bo.load(db,pid,iid)
    if not spec or spec['requirement_hash']!=req: raise ct.bad('需要当前冻结独立用例')
    spec_id=nd.digest(spec);cases=[c['id'] for c in spec['cases']]
    grouped={v:{c:[] for c in cases} for v in (parent,revision)}
    for row,ev in ct.all_rows(db):
        if (row.project_id,row.interview_id)!=(pid,iid):continue
        p=ev[0]['plan'];o=p.get('oracle')
        if not o or p['revision'] not in grouped or p['policy']['image_id']!=image or o['spec']!=spec_id:continue
        if p['scope']['requirement_hash']!=req or p['scope']['handoff']!=scope['handoff']:raise ct.bad('用例来源不一致')
        if ev[-1]['event']!='finished':continue
        if p['revision']==revision and p['scope']!=scope: raise ct.bad('当前版本证据来源过期')
        final_id=audit(db,ct.ACTION,row.id)[-1].id
        if (p['revision']==parent and final_id>=boundary) or (p['revision']==revision and final_id<=boundary):raise ct.bad('前后测试顺序异常')
        outcome=ev[-1]['result']['oracle_result']['outcome']
        if outcome not in ('pass','fail'):raise ct.bad('存在不确定业务结果，不能登记经验')
        grouped[p['revision']][o['case_id']].append(dict(id=row.id,fingerprint=row.fingerprint,outcome=outcome))
    summary=[]
    for c in cases:
        old,new=grouped[parent][c],grouped[revision][c]
        if not old or not new or len({x['outcome'] for x in old})!=1 or len({x['outcome'] for x in new})!=1:
            raise ct.bad('前后用例必须全部执行且同版本重复结果一致')
        summary.append(dict(case_id=c,before=old[0]['outcome'],after=new[0]['outcome'],before_evidence=sorted(old,key=lambda x:x['id']),after_evidence=sorted(new,key=lambda x:x['id'])))
    improved=sum(x['before']=='fail' and x['after']=='pass' for x in summary)
    regressed=sum(x['before']=='pass' and x['after']=='fail' for x in summary)
    if regressed:kind='regression_observation'
    elif improved and all(x['after']=='pass' for x in summary):kind='bounded_improvement_observation'
    else:raise ct.bad('没有满足登记条件的完整改善或退化')
    return dict(protocol='r12d-review-experience-v1',project_id=pid,interview_id=iid,parent=parent,revision=revision,
                spec=spec_id,image_id=image,merge_fingerprint=nd.digest(entry),kind=kind,case_count=len(cases),improved=improved,regressed=regressed,cases=summary,**FLAGS)


def operate(pid,iid,req,save=False):
    ct._legacy_guard();source=ct.source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));rows=stored(db,pid,iid)
        p=derive(db,pid,iid,source,req.image_id);fp=nd.digest(p);ident=identity(p)
        if any(r['id']==ident for r in rows):raise ct.bad('相同版本对已登记（含撤回历史）')
        if save:
            if req.fingerprint!=fp:raise ct.bad('经验审批失效')
            db.add(Experience(id=ident,project_id=pid,interview_id=iid,payload=canonical(p),fingerprint=fp))
            db.add(AuditLog(action=APPROVED,target=f'{pid}:{iid}:{ident}',detail=fp));db.commit()
        return dict(id=ident,observation=p,fingerprint=fp,saved=save,**FLAGS)

@router.post('/preview')
@ct.guarded
def preview(pid:int,iid:int,req:Preview):return operate(pid,iid,req)

@router.post('/approve')
@ct.guarded
def approve(pid:int,iid:int,req:Approve):return operate(pid,iid,req,True)

@router.get('')
@ct.guarded
def listing(pid:int,iid:int):
    try:source=ct.source_snapshot(pid,iid)
    except HTTPException:source=None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));owner(db,pid,iid);rows=stored(db,pid,iid)
        for r in rows:
            valid=False
            if source and not r['withdrawn']:
                try:valid=derive(db,pid,iid,source,r['observation']['image_id'])==r['observation']
                except (HTTPException,ValueError,KeyError,TypeError):pass
            r['current_evidence_valid']=valid
        return dict(experiences=rows,**FLAGS)

@router.post('/{ident}/withdraw')
@ct.guarded
def withdraw(pid:int,iid:int,ident:nd.Hash,req:ct.Decision):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));owner(db,pid,iid)
        r=next((x for x in stored(db,pid,iid) if x['id']==ident),None)
        if not r or r['withdrawn'] or r['fingerprint']!=req.fingerprint:raise ct.bad('经验撤回审批失效')
        db.add(AuditLog(action=WITHDRAWN,target=f'{pid}:{iid}:{ident}',detail=req.fingerprint));db.commit()
        return dict(id=ident,withdrawn=True,**FLAGS)

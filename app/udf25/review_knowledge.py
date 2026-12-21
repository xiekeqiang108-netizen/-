"""R12E explicit target-scoped reuse of fixed, non-causal review advice.
Never export a source project's code, expectations, paths, IDs or free text to a model.
"""
import json
from typing import Annotated, Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog, Project
from ..project_import import canonical
from . import review_experience as ex, new_project_draft as nd, cumulative_test as ct

router=APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/review-knowledge')
target_router=APIRouter(prefix='/api/v91/projects/{pid}/review-knowledge')
APPROVED='new_project.review_knowledge_approved_r12e'
REVOKED='new_project.review_knowledge_revoked_r12e'
LIMIT=30
ADVICE={
 'bounded_improvement_observation':('independent_retest','Preserve frozen independent checks. Compare the current revision with its predecessor using the same environment. Reproduce behavior in this project; historical improvement does not identify a cause.'),
 'regression_observation':('regression_guard','Retest previously passing behavior as well as the failing case. Do not weaken existing assertions. Reproduce behavior in this project; historical regression does not identify a cause.')}
FLAGS=dict(automatic_reuse=False,causal_claim=False,model_credit_verified=False,production_ready=False,acceptance_allowed=False)

class Share(Base):
    __tablename__='new_project_review_knowledge_r12e'
    id:Mapped[str]=mapped_column(Text,primary_key=True)
    project_id:Mapped[int]=mapped_column(ForeignKey('projects.id'),index=True)
    interview_id:Mapped[int]=mapped_column(ForeignKey('interviews_v33.id'),index=True)
    target_project_id:Mapped[int]=mapped_column(ForeignKey('projects.id'),index=True)
    payload:Mapped[str]=mapped_column(Text)
    fingerprint:Mapped[str]=mapped_column(Text)

class Preview(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    experience_id:nd.Hash
    target_project_id:int=Field(gt=0)

class Approve(Preview):
    fingerprint:nd.Hash
    confirmed:Literal[True]


def check_row(db,r):
    p=json.loads(r.payload)
    if (set(p)!={'protocol','project_id','interview_id','target_project_id','experience_id','experience_fingerprint','category','advice'}
        or p['protocol']!='r12e-fixed-advice-v1' or canonical(p)!=r.payload or nd.digest(p)!=r.fingerprint or r.id!=r.fingerprint
        or (p['project_id'],p['interview_id'],p['target_project_id'])!=(r.project_id,r.interview_id,r.target_project_id)
        or (p['category'],p['advice']) not in ADVICE.values()):raise ct.bad('知识引用完整性异常')
    a=ex.audit(db,APPROVED,r.id);w=ex.audit(db,REVOKED,r.id)
    marker=f'{r.project_id}:{r.interview_id}:{r.target_project_id}:{r.fingerprint}'
    if [x.detail for x in a]!=[marker] or [x.detail for x in w] not in ([],[marker]) or (w and w[0].id<=a[0].id):raise ct.bad('知识审批审计异常')
    return p,bool(w)


def rows(db):
    result=list(db.scalars(select(Share)))
    audits=list(db.scalars(select(AuditLog).where(AuditLog.action==APPROVED)))
    revoked=list(db.scalars(select(AuditLog).where(AuditLog.action==REVOKED)))
    if sorted(x.target for x in audits)!=sorted(r.id for r in result) or any(x.target not in {r.id for r in result} for x in revoked):raise ct.bad('知识历史缺失')
    return [(r,*check_row(db,r)) for r in result]


def derive(db,pid,iid,experience_id,target):
    ex.owner(db,pid,iid)
    if not db.get(Project,target):raise HTTPException(404,'目标项目不存在')
    source=ct.source_snapshot(pid,iid)
    if target in (pid,source[0]['imported_project_id']):raise ct.bad('请选择其他独立项目')
    e=next((x for x in ex.stored(db,pid,iid) if x['id']==experience_id),None)
    if not e or e['withdrawn']:raise ct.bad('经验不存在或已撤回')
    if ex.derive(db,pid,iid,source,e['observation']['image_id'])!=e['observation']:raise ct.bad('经验来源已失效')
    category,advice=ADVICE[e['observation']['kind']]
    return dict(protocol='r12e-fixed-advice-v1',project_id=pid,interview_id=iid,target_project_id=target,experience_id=experience_id,
                experience_fingerprint=e['fingerprint'],category=category,advice=advice)


def operate(pid,iid,req,save=False):
    ct._legacy_guard()
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));history=rows(db)
        p=derive(db,pid,iid,req.experience_id,req.target_project_id);fp=nd.digest(p)
        if any(x[0].id==fp for x in history):raise ct.bad('此来源和目标已登记，含撤回记录')
        if sum(r.project_id==pid and r.interview_id==iid for r,_,_ in history)>=LIMIT:raise ct.bad('知识共享记录达到上限')
        if save:
            if req.fingerprint!=fp:raise ct.bad('知识共享审批失效')
            db.add(Share(id=fp,project_id=pid,interview_id=iid,target_project_id=req.target_project_id,payload=canonical(p),fingerprint=fp))
            db.add(AuditLog(action=APPROVED,target=fp,detail=f'{pid}:{iid}:{req.target_project_id}:{fp}'));db.commit()
        return dict(id=fp,fingerprint=fp,share=p,saved=save,**FLAGS)

@router.post('/preview')
@ct.guarded
def preview(pid:int,iid:int,req:Preview):return operate(pid,iid,req)

@router.post('/approve')
@ct.guarded
def approve(pid:int,iid:int,req:Approve):return operate(pid,iid,req,True)


def valid(db,p,revoked):
    if revoked:return False
    try:return derive(db,p['project_id'],p['interview_id'],p['experience_id'],p['target_project_id'])==p
    except (HTTPException,ValueError,KeyError,TypeError):return False

@router.get('')
@ct.guarded
def listing(pid:int,iid:int):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));ex.owner(db,pid,iid)
        return dict(shares=[dict(id=r.id,fingerprint=r.fingerprint,share=p,revoked=w,valid=valid(db,p,w)) for r,p,w in rows(db) if (r.project_id,r.interview_id)==(pid,iid)],**FLAGS)

@target_router.get('')
@ct.guarded
def available(pid:int):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        if not db.get(Project,pid):raise HTTPException(404,'目标项目不存在')
        return dict(advice=[dict(id=r.id,category=p['category'],advice=p['advice'],valid=valid(db,p,w)) for r,p,w in rows(db) if r.target_project_id==pid],**FLAGS)

@router.post('/{ident}/revoke')
@ct.guarded
def revoke(pid:int,iid:int,ident:nd.Hash,req:ct.Decision):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));ex.owner(db,pid,iid)
        item=next(((r,p,w) for r,p,w in rows(db) if r.id==ident and (r.project_id,r.interview_id)==(pid,iid)),None)
        if not item or item[2] or req.fingerprint!=ident:raise ct.bad('共享撤回审批失效')
        r,_,_=item;db.add(AuditLog(action=REVOKED,target=ident,detail=f'{pid}:{iid}:{r.target_project_id}:{ident}'));db.commit()
        return dict(id=ident,revoked=True,**FLAGS)


def select_advice(db,pid,ids):
    if not ids:return [],[]
    if len(ids)>3 or len(ids)!=len(set(ids)):raise ct.bad('最多选择3条不同知识建议')
    history={r.id:(r,p,w) for r,p,w in rows(db)};refs=[];advice=[]
    for ident in sorted(ids):
        item=history.get(ident)
        if not item or item[0].target_project_id!=pid or not valid(db,item[1],item[2]):raise ct.bad('知识建议未授权、已撤回或来源失效')
        r,p,_=item;refs.append(r.id)
        value=dict(category=p['category'],advice=p['advice'])
        if value not in advice:advice.append(value)
    return refs,advice

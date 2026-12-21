"""Opt-in structured handoffs; legacy workflows remain compatible."""
import json, hashlib
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import ForeignKey, Text, select, update
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .audited_write import audited
from .v20_models import WorkflowRun, WorkflowStep
router=APIRouter(prefix='/api/v32')
class StructuredRun(Base):
    __tablename__='structured_runs_v32'
    workflow_id: Mapped[int]=mapped_column(ForeignKey('workflow_runs.id'),primary_key=True)
class Handoff(Base):
    __tablename__='handoffs_v32'
    step_id: Mapped[int]=mapped_column(ForeignKey('workflow_steps.id'),primary_key=True)
    body: Mapped[str]=mapped_column(Text)
    fingerprint: Mapped[str]=mapped_column(Text)
    state: Mapped[str]=mapped_column(default='pending')
class Draft(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    summary: str=Field(min_length=1,max_length=4000)
    risks: list[str]=Field(max_length=50)
class Analyst(Draft):
    requirements: list[str]=Field(min_length=1,max_length=100)
    questions: list[str]
class Architect(Draft):
    modules: list[str]=Field(min_length=1)
    interfaces: list[str]
class Manager(Draft):
    tasks: list[str]=Field(min_length=1)
    acceptance: list[str]=Field(min_length=1)
class Developer(Draft):
    patch: str=Field(min_length=1,max_length=30000)
class Tester(Draft):
    test_plan: list[str]=Field(min_length=1)
class Reviewer(Draft):
    blockers: list[str]
    recommendations: list[str]
SCHEMAS=dict(analyst=Analyst,architect=Architect,pm=Manager,developer=Developer,tester=Tester,reviewer=Reviewer)
GATES={'analyst','architect','pm','reviewer'}
def instruction(role):
    return '\n仅输出 JSON，不使用 Markdown。所有产物是草案，不是执行证据。Schema: '+json.dumps(SCHEMAS[role].model_json_schema(),ensure_ascii=False)
def validate(role,raw):
    return SCHEMAS[role].model_validate_json(raw).model_dump()
def fingerprint(body): return hashlib.sha256(body.encode()).hexdigest()
def upstream(db,step):
    rows=db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id==step.workflow_id,WorkflowStep.id<step.id).order_by(WorkflowStep.id)).all()
    result=[]
    for row in rows:
        h=db.get(Handoff,row.id)
        if not h or h.state!='approved' or fingerprint(h.body)!=h.fingerprint:
            raise HTTPException(409,'Upstream handoff not approved or invalid')
        result.append({'step_id':row.id,'fingerprint':h.fingerprint,'artifact':json.loads(h.body)['artifact']})
    return result
def save(db,step,output,parents):
    artifact=validate(step.role_code,output)
    body=json.dumps({'schema_version':1,'role':step.role_code,'artifact':artifact,'parents':[{'step_id':p['step_id'],'fingerprint':p['fingerprint']} for p in parents]},ensure_ascii=False,sort_keys=True)
    db.add(Handoff(step_id=step.id,body=body,fingerprint=fingerprint(body),state='pending' if step.role_code in GATES else 'approved'))
    return body
@router.post('/workflows/{wid}/enable')
def enable(wid:int,db:Session=Depends(get_db)):
    from .workflow_models import QueueEntry
    if not db.get(WorkflowRun,wid): raise HTTPException(404,'Workflow missing')
    if db.get(QueueEntry,wid) or db.get(StructuredRun,wid) or db.scalar(select(WorkflowStep.id).where(WorkflowStep.workflow_id==wid,WorkflowStep.status!='pending')): raise HTTPException(409,'Enable only on new unqueued workflow')
    db.add(StructuredRun(workflow_id=wid)); db.commit(); return {'enabled':True}
@router.get('/schemas')
def schemas(): return {k:v.model_json_schema() for k,v in SCHEMAS.items()}
@router.get('/workflows/{wid}/handoffs')
def handoffs(wid:int,db:Session=Depends(get_db)):
    return [{'step_id':h.step_id,'body':json.loads(h.body),'fingerprint':h.fingerprint,'state':h.state} for h in db.scalars(select(Handoff).join(WorkflowStep).where(WorkflowStep.workflow_id==wid).order_by(Handoff.step_id))]
class Approval(BaseModel):
    fingerprint: str
    approved: bool
@router.post('/workflows/{wid}/handoffs/{sid}/decision')
def decision(wid:int,sid:int,p:Approval,db:Session=Depends(get_db)):
    s=db.get(WorkflowStep,sid); h=db.get(Handoff,sid)
    if not s or s.workflow_id!=wid or not h: raise HTTPException(404,'Handoff missing')
    if h.fingerprint!=p.fingerprint or fingerprint(h.body)!=p.fingerprint: raise HTTPException(409,'Fingerprint mismatch')
    state='approved' if p.approved else 'rejected'
    workflow = db.get(WorkflowRun, wid)
    if not workflow:
        raise HTTPException(404, 'Workflow missing')
    with audited(db, 'handoff.' + state, workflow.project_id) as receipt:
        changed = db.execute(update(Handoff).where(
            Handoff.step_id == sid, Handoff.state == 'pending',
            Handoff.fingerprint == p.fingerprint, Handoff.body == h.body
        ).values(state=state))
        if changed.rowcount != 1:
            raise HTTPException(409, 'Already decided or changed')
        receipt.target = str(sid)
        receipt.detail += f" workflow={wid} decision={state}"
    return {'state':state}

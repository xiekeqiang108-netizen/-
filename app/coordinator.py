"""Persistent, operator-driven coordination. No background execution or delivery."""
from sqlalchemy import String, ForeignKey, select, update
from sqlalchemy.orm import Mapped, mapped_column, Session
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from .db import Base, get_db
from .v20_models import WorkflowRun, WorkflowStep
from .models import AIProfile
from .knowledge import context
from .model_gateway import local_endpoint

router = APIRouter(prefix='/api/v30')
from .workflow_models import QueueEntry

class Enqueue(BaseModel):
    workflow_id: int
    priority: int = Field(default=0, ge=0, le=100)
class Advance(BaseModel):
    profile_id: int
    include_knowledge: bool = False

def entry(db, wid):
    e=db.get(QueueEntry,wid)
    if not e: raise HTTPException(404,'Queue entry not found')
    return e

@router.post('/queue')
def enqueue(p:Enqueue, db:Session=Depends(get_db)):
    from .collaboration import StructuredRun
    if db.get(StructuredRun,p.workflow_id): raise HTTPException(409,"Structured workflow requires manual handoff approval")
    if not db.get(WorkflowRun,p.workflow_id): raise HTTPException(404,'Workflow not found')
    if db.get(QueueEntry,p.workflow_id): raise HTTPException(409,'Already queued')
    db.add(QueueEntry(workflow_id=p.workflow_id,priority=p.priority)); db.commit()
    return {'workflow_id':p.workflow_id,'state':'queued'}

@router.get('/queue')
def queue(db:Session=Depends(get_db)):
    result=[]
    for e in db.scalars(select(QueueEntry).order_by(QueueEntry.priority.desc(),QueueEntry.workflow_id)):
        r=db.get(WorkflowRun,e.workflow_id)
        if not r: continue
        steps=list(db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id==r.id).order_by(WorkflowStep.id)))
        result.append(dict(workflow_id=r.id,project_id=r.project_id,title=r.title,priority=e.priority,state=e.state,completed=sum(s.status=='completed' for s in steps),total=len(steps)))
    return result

@router.post('/queue/{wid}/{action}')
def transition(wid:int,action:str,db:Session=Depends(get_db)):
    allowed={'pause':('queued','paused'),'resume':('paused','queued'),'cancel':('queued','cancelled')}
    if action not in allowed: raise HTTPException(400,'Unknown action')
    entry(db,wid); old,new=allowed[action]
    changed=db.execute(update(QueueEntry).where(QueueEntry.workflow_id==wid,QueueEntry.state==old).values(state=new)).rowcount
    if not changed: raise HTTPException(409,'Invalid transition')
    db.commit(); return {'state':new}

@router.post('/advance/{wid}')
async def advance(wid:int,p:Advance,db:Session=Depends(get_db)):
    from .workflow_models import Schedule
    if db.get(Schedule,wid): raise HTTPException(409,"Managed by V3.1 scheduler")
    return await advance_internal(wid,p,db)

async def advance_internal(wid,p,db):
    from .workflow_actions import actions
    from .v20_schemas import StepRun
    entry(db,wid)
    r=db.get(WorkflowRun,wid); profile=db.get(AIProfile,p.profile_id)
    if not r or not profile: raise HTTPException(404,'Workflow or profile not found')
    if p.include_knowledge and not local_endpoint(profile.base_url): raise HTTPException(403,'Knowledge injection restricted to local endpoint')
    changed=db.execute(update(QueueEntry).where(QueueEntry.workflow_id==wid,QueueEntry.state=='queued').values(state='running')).rowcount
    if not changed: raise HTTPException(409,'Not queued')
    db.commit()
    state='queued'
    try:
        step=db.scalar(select(WorkflowStep).where(WorkflowStep.workflow_id==wid,WorkflowStep.status!='completed').order_by(WorkflowStep.id))
        if step:
            await actions().step(wid,step.id,StepRun(profile_id=p.profile_id,include_knowledge=p.include_knowledge),db)
        if not db.scalar(select(WorkflowStep).where(WorkflowStep.workflow_id==wid,WorkflowStep.status!='completed')): state='review_pending'
        return {'state':state,'workflow_id':wid}
    finally:
        db.rollback()
        db.execute(update(QueueEntry).where(QueueEntry.workflow_id==wid,QueueEntry.state=='running').values(state=state)); db.commit()

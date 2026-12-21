"""Opt-in baseline-bound local draft execution, never delivery."""
import asyncio
import hashlib
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import ForeignKey, select, update, delete
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, SessionLocal, get_db
from .baseline import BaselineRun, verify
from .collaboration import Handoff, fingerprint
from .models import AIProfile
from .model_gateway import local_endpoint
from .v20_models import WorkflowStep

router=APIRouter(prefix='/api/v41')
from .workflow_models import AutoFlow

class Authorization(BaseModel):
    profile_id:int
    approved:bool=False

from .workflow_models import profile_hash

@router.post('/workflows/{wid}/authorize')
async def authorize(wid:int,p:Authorization,db:Session=Depends(get_db)):
    profile=db.get(AIProfile,p.profile_id)
    if not db.get(BaselineRun,wid) or not profile: raise HTTPException(404,'Baseline or profile missing')
    verify(db,wid)
    if not p.approved or not local_endpoint(profile.base_url): raise HTTPException(403,'Local draft authorization required')
    if db.get(AutoFlow,wid) or db.scalar(select(WorkflowStep.id).where(WorkflowStep.workflow_id==wid,WorkflowStep.status!='pending')): raise HTTPException(409,'Only new workflow can be authorized')
    db.add(AutoFlow(workflow_id=wid,profile_id=profile.id,profile_hash=profile_hash(profile))); db.commit()
    return {'state':'ready'}

@router.get('/workflows')
def listing(db:Session=Depends(get_db)):
    return [{'workflow_id':a.workflow_id,'profile_id':a.profile_id,'state':a.state} for a in db.scalars(select(AutoFlow))]

def next_step(db,wid):
    verify(db,wid)
    for step in db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id==wid).order_by(WorkflowStep.id)):
        if step.status=='failed': return 'error',None
        if step.status=='pending': return 'ready',step.id
        h=db.get(Handoff,step.id)
        if step.status!='completed' or not h or fingerprint(h.body)!=h.fingerprint: return 'error',None
        if h.state=='pending': return 'waiting_approval',None
        if h.state!='approved': return 'rejected',None
    return 'drafts_complete',None

async def tick():
    from .workflow_actions import actions
    from .draft_models import DraftCheckpoint
    from .v20_schemas import StepRun
    with SessionLocal() as db:
        # Waiting jobs are inspected without starving ready jobs.
        ids=list(db.scalars(select(AutoFlow.workflow_id).where(AutoFlow.state.in_(['ready','waiting_approval'])).order_by(AutoFlow.workflow_id)))
        for wid in ids:
            a=db.get(AutoFlow,wid)
            old=a.state
            if not db.execute(update(AutoFlow).where(AutoFlow.workflow_id==wid,AutoFlow.state==old).values(state='running')).rowcount:
                db.rollback(); continue
            db.execute(delete(DraftCheckpoint).where(DraftCheckpoint.workflow_id==wid))
            db.commit()
            state='error'; executed=False
            try:
                a=db.get(AutoFlow,wid); p=db.get(AIProfile,a.profile_id)
                if not p or not local_endpoint(p.base_url) or profile_hash(p)!=a.profile_hash: raise ValueError('Profile changed')
                state,sid=next_step(db,wid)
                if sid is not None:
                    state='error'; executed=True
                    from .dispatch import selected
                    p=selected(db,wid,sid) or p
                    db.add(DraftCheckpoint(workflow_id=wid,step_id=sid,profile_id=p.id,profile_hash=profile_hash(p)))
                    db.commit()
                    await actions().step(wid,sid,StepRun(profile_id=p.id),db)
                    state,_=next_step(db,wid)
            except asyncio.CancelledError:
                db.rollback(); state='error'; raise
            except Exception:
                db.rollback(); state='error'
            finally:
                db.execute(update(AutoFlow).where(AutoFlow.workflow_id==wid,AutoFlow.state=='running').values(state=state)); db.commit()
            if executed: return True
        return False

@router.post('/workflows/{wid}/cancel')
def cancel(wid:int,db:Session=Depends(get_db)):
    if not db.execute(update(AutoFlow).where(AutoFlow.workflow_id==wid,AutoFlow.state.in_(['ready','waiting_approval'])).values(state='cancelled')).rowcount: raise HTTPException(409,'Cannot cancel now')
    db.commit(); return {'state':'cancelled'}

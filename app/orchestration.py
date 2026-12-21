"""Opt-in validation continuation after approved local drafts; no automatic merge."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import select, update
from sqlalchemy.orm import Session, Mapped, mapped_column
from .db import Base, get_db, SessionLocal
from .autoflow import AutoFlow, next_step
from .baseline import BaselineRun, verify
from .v20_models import WorkflowRun, ExecutionProposal
from .validation_flow import ValidationRun, validate
from .integration import candidate, Confirm

router=APIRouter(prefix='/api/v71/projects/{pid}/workflows/{wid}')
class Pipeline(Base):
    __tablename__='pipeline_v71'
    workflow_id: Mapped[int]=mapped_column(primary_key=True)
    project_id: Mapped[int]
    state: Mapped[str]
    detail: Mapped[str]=mapped_column(default='')
class Approval(BaseModel):
    approved: StrictBool=False

def scoped(db,pid,wid):
    run=db.get(WorkflowRun,wid)
    if not run or run.project_id!=pid: raise HTTPException(404,'Workflow missing')
    return run

@router.post('/pipeline')
def authorize(pid:int,wid:int,p:Approval,db:Session=Depends(get_db)):
    scoped(db,pid,wid)
    if not p.approved: raise HTTPException(403,'Explicit validation authorization required')
    verify(db,wid)
    a=db.get(AutoFlow,wid)
    if not db.get(BaselineRun,wid) or not a or a.state not in ('ready','waiting_approval','drafts_complete') or db.get(Pipeline,wid) or db.get(ValidationRun,wid):
        raise HTTPException(409,'Unavailable pipeline')
    db.add(Pipeline(workflow_id=wid,project_id=pid,state='waiting_drafts'))
    db.commit()
    return status(pid,wid,db)

@router.get('/pipeline')
def status(pid:int,wid:int,db:Session=Depends(get_db)):
    scoped(db,pid,wid)
    p=db.get(Pipeline,wid)
    if not p: raise HTTPException(404,'Pipeline missing')
    v=db.get(ValidationRun,wid)
    proposal=db.get(ExecutionProposal,v.proposal_id) if v else None
    return {'state':p.state,'detail':p.detail,'proposal_id':v.proposal_id if v else None,'proposal_status':proposal.status if proposal else None,'manual_delivery_required':True}

@router.post('/pipeline/cancel')
def cancel(pid:int,wid:int,db:Session=Depends(get_db)):
    scoped(db,pid,wid)
    if not db.execute(update(Pipeline).where(Pipeline.workflow_id==wid,Pipeline.state=='waiting_drafts').values(state='cancelled')).rowcount: raise HTTPException(409,'Cannot cancel validation continuation')
    db.commit(); return status(pid,wid,db)

def tick():
    with SessionLocal() as db:
        for p in list(db.scalars(select(Pipeline).where(Pipeline.state=='waiting_drafts').order_by(Pipeline.workflow_id))):
            wid,pid=p.workflow_id,p.project_id
            a=db.get(AutoFlow,wid)
            if a and a.state in ('ready','waiting_approval','running'): continue
            if not db.execute(update(Pipeline).where(Pipeline.workflow_id==wid,Pipeline.state=='waiting_drafts').values(state='running')).rowcount:
                db.rollback(); continue
            db.commit()
            state,detail='blocked','Draft workflow unavailable'
            try:
                if a and a.state=='drafts_complete' and next_step(db,wid)[0]=='drafts_complete':
                    if db.get(ValidationRun,wid): raise ValueError('Existing validation; inspect manually')
                    _,_,token=candidate(db,pid,wid)
                    result=validate(pid,wid,Confirm(fingerprint=token),db)
                    state,detail=result['state'],result['detail']
            except Exception as exc:
                db.rollback(); state,detail='error',type(exc).__name__
            db.execute(update(Pipeline).where(Pipeline.workflow_id==wid,Pipeline.state=='running').values(state=state,detail=detail)); db.commit()
            return True
        return False

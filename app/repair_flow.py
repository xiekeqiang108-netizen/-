"""Opt-in one-shot local repair and independent review continuation."""
from .workflow_actions import RepairRequest
from .workflow_actions import actions
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session, Mapped, mapped_column
from .db import Base, get_db, SessionLocal
from .orchestration import Pipeline, scoped
from .validation_flow import ValidationRun
from .models import AIProfile
from .model_gateway import local_endpoint
from .quality import digest
from .independent_review import identity, review, Request
from .repair_review import token
from .v20_models import ExecutionProposal
from .v23_models import RepairAttempt
router=APIRouter(prefix='/api/v72/projects/{pid}/workflows/{wid}')
class RepairFlow(Base):
    __tablename__='repair_flow_v72'
    workflow_id: Mapped[int]=mapped_column(primary_key=True)
    project_id: Mapped[int]
    root_id: Mapped[int]
    author_id: Mapped[int]
    reviewer_id: Mapped[int]
    config: Mapped[str]
    limit: Mapped[int]
    state: Mapped[str]=mapped_column(default='ready')
    child_id: Mapped[int|None]=mapped_column(nullable=True)
class Approval(BaseModel):
    approved: StrictBool=False
    author_id: int
    reviewer_id: int
    max_attempts: int=Field(default=3,strict=True,ge=1,le=3)
def profiles(db,a,b):
    x,y=db.get(AIProfile,a),db.get(AIProfile,b)
    if not x or not y or a==b or identity(x)==identity(y) or not all(local_endpoint(p.base_url) for p in (x,y)):
        raise HTTPException(409,'Distinct local profiles required')
    return digest([[p.id,p.provider,p.base_url,p.model,p.api_key_env] for p in (x,y)])
@router.post('/repair-flow')
def authorize(pid:int,wid:int,p:Approval,db:Session=Depends(get_db)):
    scoped(db,pid,wid)
    if not p.approved: raise HTTPException(403,'Explicit repair and review authorization required')
    pipe,v=db.get(Pipeline,wid),db.get(ValidationRun,wid)
    if not pipe or not v or pipe.state!='test_failed' or v.state!='test_failed' or db.get(RepairFlow,wid) or db.scalar(select(RepairAttempt.id).where(RepairAttempt.root_id==v.proposal_id).limit(1)):
        raise HTTPException(409,'Fresh failed pipeline required')
    db.add(RepairFlow(workflow_id=wid,project_id=pid,root_id=v.proposal_id,author_id=p.author_id,reviewer_id=p.reviewer_id,config=profiles(db,p.author_id,p.reviewer_id),limit=p.max_attempts)); db.commit()
    return status(pid,wid,db)
@router.get('/repair-flow')
def status(pid:int,wid:int,db:Session=Depends(get_db)):
    scoped(db,pid,wid); r=db.get(RepairFlow,wid)
    if not r: raise HTTPException(404,'Repair flow missing')
    return dict(state=r.state,child_id=r.child_id,human_approval_required=True)
async def tick():
    with SessionLocal() as db:
        wid=db.scalar(select(RepairFlow.workflow_id).where(RepairFlow.state=='ready').order_by(RepairFlow.workflow_id).limit(1))
        if wid is None: return False
        if not db.execute(update(RepairFlow).where(RepairFlow.workflow_id==wid,RepairFlow.state=='ready').values(state='running')).rowcount:
            db.rollback(); return False
        db.commit(); r=db.get(RepairFlow,wid)
        try:
            if profiles(db,r.author_id,r.reviewer_id)!=r.config or db.scalar(select(RepairAttempt.id).where(RepairAttempt.root_id==r.root_id).limit(1)):
                raise ValueError('Stale authorization')
            await actions().repair(r.project_id,r.root_id,RepairRequest(profile_id=r.author_id,max_attempts=r.limit,approved=True),db)
            a=db.scalar(select(RepairAttempt).where(RepairAttempt.root_id==r.root_id,RepairAttempt.status=='passed'))
            if not a: r.state='repair_stopped'
            else:
                r.child_id=a.child_id; db.commit()
                if profiles(db,r.author_id,r.reviewer_id)!=r.config: raise ValueError('Stale authorization')
                p=db.get(ExecutionProposal,a.child_id)
                result=await review(r.project_id,p.id,Request(profile_id=r.reviewer_id,fingerprint=token(db,p),approved=True),db)
                r.state='awaiting_human_review' if result['approved'] else 'review_rejected'
        except Exception:
            db.rollback(); r.state='error'
        db.commit(); return True

"""Separate review of repaired code, bound to current runner evidence."""
from .workflow_actions import actions
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column, Session
from pydantic import BaseModel, Field
from .db import Base, get_db
from .v23_models import RepairAttempt
from .v20_models import ExecutionProposal, TestRun
from .quality import digest, manifest
from .models import Project

router=APIRouter(prefix='/api/v52/projects/{pid}/proposals/{proposal_id}')
class RepairReview(Base):
    __tablename__='repair_reviews_v52'
    proposal_id: Mapped[int]=mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    note: Mapped[str]

class ReviewInput(BaseModel):
    fingerprint: str
    approved: bool=False
    note: str=Field(min_length=1,max_length=4000)

def token(db,p):
    latest_id = db.scalar(select(TestRun.id).where(TestRun.project_id==p.project_id, TestRun.proposal_id==p.id, TestRun.test_name=='Docker isolated pytest').order_by(TestRun.id.desc()).limit(1))
    return digest([p.id,latest_id,p.patch_text,manifest(actions().workspace(db.get(Project,p.project_id))),manifest(actions().staged_workspace(p.project_id,p.id))])

def reasons(db,p):
    if db.scalar(select(RepairAttempt).where(RepairAttempt.parent_id==p.id)):
        return ['Proposal superseded by repair attempt']
    attempt=db.scalar(select(RepairAttempt).where(RepairAttempt.child_id==p.id))
    if not attempt: return []
    if attempt.status!='passed': return ['Repair has not passed']
    from .review_models import requirement
    fingerprint=token(db,p)
    review=db.get(RepairReview,p.id)
    return requirement(db,p,attempt,fingerprint) + (['Fresh independent repair review required'] if not review or review.fingerprint!=fingerprint else [])

def get_child(db,pid,proposal_id):
    p=db.get(ExecutionProposal,proposal_id)
    if not p or p.project_id!=pid or not db.scalar(select(RepairAttempt).where(RepairAttempt.child_id==p.id,RepairAttempt.status=='passed')):
        raise HTTPException(404,'Passing repair not found')
    return p

@router.get('/review')
def preview(pid:int,proposal_id:int,db:Session=Depends(get_db)):
    p=get_child(db,pid,proposal_id)
    return {'fingerprint':token(db,p),'patch_text':p.patch_text,'summary':p.summary}

@router.post('/review')
def approve(pid:int,proposal_id:int,payload:ReviewInput,db:Session=Depends(get_db)):
    p=get_child(db,pid,proposal_id)
    if not payload.approved or not payload.note.strip() or p.status!='pending' or payload.fingerprint!=token(db,p):
        raise HTTPException(409,'Explicit current review required')
    report=actions().quality(pid,proposal_id,db)
    if any(r!='Fresh independent repair review required' for r in report['reasons']):
        raise HTTPException(409,'Quality evidence missing or blocked')
    db.merge(RepairReview(proposal_id=p.id,fingerprint=payload.fingerprint,note=payload.note)); db.commit()
    return {'reviewed':True,'delivery_approval_required':True}

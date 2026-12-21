"""Explicit one-shot validation of approved structured drafts; never merges code."""
from .workflow_actions import actions
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, Mapped, mapped_column
from sqlalchemy.exc import IntegrityError
from .db import Base, get_db
from .integration import candidate, create, Confirm
from .quality import manifest, findings
from .v20_models import ExecutionProposal
from .models import Project

router = APIRouter(prefix='/api/v43/projects/{pid}/workflows/{wid}')

class ValidationRun(Base):
    __tablename__ = 'validation_runs_v43'
    workflow_id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int]
    proposal_id: Mapped[int]
    state: Mapped[str]
    detail: Mapped[str] = mapped_column(default='')

@router.get('/validation')
def status(pid:int,wid:int,db:Session=Depends(get_db)):
    r=db.get(ValidationRun,wid)
    if not r or r.project_id!=pid: raise HTTPException(404,'Validation missing')
    return {'proposal_id':r.proposal_id,'state':r.state,'detail':r.detail,'manual_approval_required':True}

@router.post('/validation')
def validate(pid:int,wid:int,p:Confirm,db:Session=Depends(get_db)):
    _,_,token=candidate(db,pid,wid)
    if token!=p.fingerprint: raise HTTPException(409,'Fingerprint mismatch')
    if db.get(ValidationRun,wid): raise HTTPException(409,'Already attempted; inspect validation record')
    proposal_id=create(pid,wid,p,db)['proposal_id']
    proposal=db.get(ExecutionProposal,proposal_id)
    if proposal.status!='pending': raise HTTPException(409,'Pending proposal required')
    r=ValidationRun(workflow_id=wid,project_id=pid,proposal_id=proposal_id,state='running')
    db.add(r)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409,'Concurrent validation')
    try:
        actions().stage(pid,proposal_id,db)
        source=manifest(actions().workspace(db.get(Project,pid)))
        staged=manifest(actions().staged_workspace(pid,proposal_id))
        if findings(source,staged) or set(source)-set(staged):
            r.state='blocked'; r.detail='Protected changes or deletions'
        elif actions().validate(pid,proposal_id,db)['test_run']['status']!='passed':
            r.state='syntax_failed'; r.detail='Repair requires review'
        else:
            outcome=actions().test(pid,proposal_id,db)['test_run']
            if outcome['status']=='passed' and actions().quality(pid,proposal_id,db)['eligible']:
                r.state='awaiting_approval'; r.detail='Matching runner evidence; offline delivery still required'
            elif outcome['exit_code']==1:
                r.state='test_failed'; r.detail='Inspect failure before authorizing existing repair endpoint'
            else:
                r.state='blocked'; r.detail='Runner or evidence failure; manual investigation'
    except Exception as exc:
        db.rollback(); r.state='error'; r.detail=type(exc).__name__
    db.commit()
    return status(pid,wid,db)

"""Human review of imported findings; no task execution or issue closure."""
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict, model_validator
from sqlalchemy import ForeignKey, String, Text, Integer, select, text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, SessionLocal
from .models import AuditLog
from .project_import import ImportedBaseline, canonical, digest
from .import_issues import ImportIssueLedger, get_issues

from .import_architecture_issues import ArchitectureIssueLedger, load_supplement, verify_row

router = APIRouter(prefix='/api/project-inspection/projects')
MAX_REVISIONS = 20

class IssueReview(Base):
    __tablename__ = 'import_issue_reviews_r21'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    issue_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class ReviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Literal['confirmed','dismissed','needs_review']
    priority: Literal['P0','P1','P2','P3'] | None = None
    rationale: str = Field(min_length=5,max_length=2000)
    acceptance: str = Field(default='',max_length=2000)

    @model_validator(mode='after')
    def check(self):
        if self.decision == 'confirmed':
            if self.priority is None or len(self.acceptance)<5:
                raise ValueError('确认问题必须指定优先级及验收条件')
        elif self.priority is not None or self.acceptance:
            raise ValueError('非确认问题不得指定执行优先级或验收条件')
        return self

class ReviewApproval(ReviewInput):
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')


def _context(db, project_id, ledger, supplement):
    fp = ledger['approval_fingerprint']
    row = db.get(ImportIssueLedger, project_id)
    baseline = db.get(ImportedBaseline, project_id)
    if (row is None or baseline is None or row.fingerprint != fp or
        row.issues_json != canonical(ledger['plan']) or
        baseline.fingerprint != ledger['plan']['baseline_fingerprint'] or
        row.baseline_fingerprint != baseline.fingerprint):
        raise HTTPException(409,'台账或基线已变化')
    issues = {i['issue_id']: i for i in ledger['plan']['issues']}
    fingerprints = {i:fp for i in issues}
    supplemental_row = db.get(ArchitectureIssueLedger,project_id)
    if supplemental_row is not None or supplement is not None:
        verify_row(supplemental_row,supplement)
        for issue in supplement['plan']['issues']:
            i=issue['issue_id']
            if i in issues:
                raise HTTPException(409,'问题标识冲突')
            issues[i]=issue
            fingerprints[i]=supplement['approval_fingerprint']
    histories = {i: [] for i in issues}
    rows = db.scalars(select(IssueReview).where(IssueReview.project_id==project_id).order_by(IssueReview.issue_id,IssueReview.revision)).all()
    try:
        for record in rows:
            h=histories[record.issue_id]
            payload=json.loads(record.payload)
            expected=_payload(project_id,fingerprints[record.issue_id],issues[record.issue_id],h,ReviewInput.model_validate(payload['review']))
            if (record.revision!=len(h)+1 or len(h)>=MAX_REVISIONS or payload!=expected or
                record.payload!=canonical(expected) or record.fingerprint!=_fingerprint(expected)):
                raise ValueError('Review integrity mismatch')
            h.append({'payload':payload,'fingerprint':record.fingerprint})
    except (ValueError,KeyError,TypeError):
        raise HTTPException(409,'问题复核记录完整性异常') from None
    return issues,histories,fingerprints


def _fingerprint(payload):
    return digest(canonical(payload).encode())


def _payload(project_id,ledger_fp,issue,history,review):
    return {'project_id':project_id,'ledger_fingerprint':ledger_fp,'issue':issue,
            'revision':len(history)+1,'previous_fingerprint':history[-1]['fingerprint'] if history else None,
            'review':review.model_dump(),'execution_allowed':False,'closed':False}


def _plan(db,project_id,issue_id,ledger,review,supplement):
    issues,histories,fingerprints=_context(db,project_id,ledger,supplement)
    if issue_id not in issues:
        raise HTTPException(404,'未找到本项目的问题')
    history=histories[issue_id]
    if len(history)>=MAX_REVISIONS:
        raise HTTPException(409,'复核修订次数已达上限')
    payload=_payload(project_id,fingerprints[issue_id],issues[issue_id],history,review)
    return {'plan':payload,'approval_fingerprint':_fingerprint(payload)}

@router.get('/{project_id}/issue-reviews')
def list_reviews(project_id:int):
    ledger=get_issues(project_id)
    supplement=load_supplement(project_id,ledger)
    with SessionLocal() as db:
        issues,histories,fingerprints=_context(db,project_id,ledger,supplement)
        return {'project_id':project_id,'ledger_fingerprint':ledger['approval_fingerprint'],
                'issues':[{'issue':issue,'history':histories[i],
                           'status':histories[i][-1]['payload']['review']['decision'] if histories[i] else 'needs_review',
                           'execution_allowed':False,'closed':False} for i,issue in issues.items()]}

@router.post('/{project_id}/issue-reviews/{issue_id}/preview')
def preview(project_id:int,issue_id:str,review:ReviewInput):
    ledger=get_issues(project_id)
    supplement=load_supplement(project_id,ledger)
    with SessionLocal() as db:
        return _plan(db,project_id,issue_id,ledger,review,supplement)

@router.post('/{project_id}/issue-reviews/{issue_id}')
def commit(project_id:int,issue_id:str,approval:ReviewApproval):
    ledger=get_issues(project_id)
    supplement=load_supplement(project_id,ledger)
    review=ReviewInput.model_validate(approval.model_dump(exclude={'fingerprint'}))
    with SessionLocal() as db:
        # Serialize revision allocation in SQLite; stale previews must be re-approved.
        db.execute(text('BEGIN IMMEDIATE'))
        result=_plan(db,project_id,issue_id,ledger,review,supplement)
        if result['approval_fingerprint']!=approval.fingerprint:
            raise HTTPException(409,'复核审批已失效，请重新预览')
        payload=result['plan']
        db.add(IssueReview(project_id=project_id,issue_id=issue_id,revision=payload['revision'],
                           payload=canonical(payload),fingerprint=approval.fingerprint))
        db.add(AuditLog(action='import.issue_reviewed',target=str(project_id),detail=approval.fingerprint))
        db.commit()
        return result

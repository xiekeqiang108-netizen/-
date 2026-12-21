"""Review-only issue ledger derived from the approved import baseline."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, SessionLocal
from .models import Project, AuditLog
from .project_import import ImportedBaseline, read_baseline, canonical, digest

router = APIRouter(prefix='/api/project-inspection/projects')

class ImportIssueLedger(Base):
    __tablename__ = 'import_issue_ledgers_r20'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    baseline_fingerprint: Mapped[str] = mapped_column(String(64))
    issues_json: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class Approval(BaseModel):
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')


def blocked(db, project_id):
    project = db.get(Project, project_id)
    return (project is not None and project.status == 'import_review') or db.get(ImportedBaseline, project_id) is not None


def require_development(db, project_id):
    if blocked(db, project_id):
        raise HTTPException(409, '导入项目仍处于只读审查阶段，不允许研发执行')


def build_plan(project_id):
    baseline, _ = read_baseline(project_id)
    plan = baseline['plan']
    issues = []
    for finding in plan['report']['findings']:
        path = finding['path']
        item = {'code': finding['code'], 'path': path, 'line': finding['line'],
                'source_sha256': plan['selected_sha256'].get(path),
                'status': 'needs_review', 'execution_allowed': False}
        item['issue_id'] = digest(canonical(item).encode())
        if not any(x['issue_id']==item['issue_id'] for x in issues):
            issues.append(item)
    result = {'project_id': project_id, 'baseline_fingerprint': baseline['approval_fingerprint'],
              'issues': issues, 'mode': 'review_only', 'production_ready': False}
    return result, digest(canonical(result).encode())


@router.get('/{project_id}/issues-preview')
def preview(project_id: int):
    plan, fp = build_plan(project_id)
    return {'plan': plan, 'approval_fingerprint': fp}


@router.post('/{project_id}/issues')
def register(project_id: int, approval: Approval):
    plan, fp = build_plan(project_id)
    if fp != approval.fingerprint:
        raise HTTPException(409, '整改台账审批已失效')
    from sqlalchemy.exc import IntegrityError
    with SessionLocal() as db:
        if db.get(ImportIssueLedger, project_id) is not None:
            raise HTTPException(409, '整改台账已登记')
        row = db.get(ImportedBaseline, project_id)
        if row is None or row.fingerprint != plan['baseline_fingerprint']:
            raise HTTPException(409, '导入基线发生变化')
        db.add(ImportIssueLedger(project_id=project_id, baseline_fingerprint=row.fingerprint,
                                  issues_json=canonical(plan), fingerprint=fp))
        db.add(AuditLog(action='import.issues_registered', target=str(project_id), detail=fp))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, '整改台账登记冲突') from None
    return {'plan': plan, 'approval_fingerprint': fp}


@router.get('/{project_id}/issues')
def get_issues(project_id: int):
    plan, fp = build_plan(project_id)
    with SessionLocal() as db:
        row = db.get(ImportIssueLedger, project_id)
        if row is None:
            raise HTTPException(404, '尚未登记整改台账')
        if row.fingerprint != fp or row.baseline_fingerprint != plan['baseline_fingerprint'] or row.issues_json != canonical(plan):
            raise HTTPException(409, '整改台账完整性异常')
    return {'plan': plan, 'approval_fingerprint': fp}

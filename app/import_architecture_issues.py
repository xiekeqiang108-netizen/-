"""Approved architecture supplements, without rewriting earlier issue histories."""
from fastapi import APIRouter, HTTPException
from sqlalchemy import ForeignKey, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, SessionLocal
from .models import AuditLog
from .project_import import canonical, digest, ImportedBaseline, read_baseline
from .import_issues import Approval, ImportIssueLedger, get_issues
from .import_architecture import build_report

router = APIRouter(prefix='/api/project-inspection/projects')
MAX_ISSUES = 500

class ArchitectureIssueLedger(Base):
    __tablename__ = 'architecture_issue_ledgers_r23'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))


def build_plan(project_id, original):
    report = build_report(project_id)
    baseline, _ = read_baseline(project_id)
    fp = original['plan']['baseline_fingerprint']
    if report['baseline_fingerprint'] != fp or baseline['approval_fingerprint'] != fp:
        raise HTTPException(409, '架构报告与原台账基线不一致')
    hashes = baseline['plan']['selected_sha256']
    issues = []
    def add(code, path, line, evidence):
        item = dict(code=code, path=path, line=line, source_sha256=hashes.get(path),
                    evidence=evidence, status='needs_review', execution_allowed=False,
                    origin='architecture', report_fingerprint=report['report_fingerprint'])
        item['issue_id'] = digest(canonical(item).encode())
        issues.append(item)
        if len(issues)>MAX_ISSUES:
            raise HTTPException(409, '架构线索超过登记上限，请先缩小项目范围')
    for group in report['cycle_groups']:
        add('STATIC_CYCLE_REVIEW', group[0], None,
            {'members': [{'path':p,'sha256':hashes[p]} for p in group]})
    for entry in report['ambiguous_imports']:
        add('AMBIGUOUS_IMPORT_REVIEW',entry['path'],entry['line'], {'name':entry['name']})
    # Unresolved imports and modules without incoming edges are not automatically debts.
    plan = dict(project_id=project_id, baseline_fingerprint=fp,
                original_ledger_fingerprint=original['approval_fingerprint'],
                report_fingerprint=report['report_fingerprint'], issues=issues,
                mode='review_only', production_ready=False)
    return {'plan':plan,'approval_fingerprint':digest(canonical(plan).encode())}


def verify_row(row, supplement):
    if row is None or supplement is None or row.fingerprint != supplement['approval_fingerprint'] or row.payload != canonical(supplement['plan']):
        raise HTTPException(409,'架构补充台账完整性异常')


def load_supplement(project_id, original):
    with SessionLocal() as db:
        row = db.get(ArchitectureIssueLedger,project_id)
        if row is None:
            return None
    result=build_plan(project_id,original)
    verify_row(row,result)
    return result


@router.get('/{project_id}/architecture-issues-preview')
def preview(project_id:int):
    return build_plan(project_id,get_issues(project_id))


@router.post('/{project_id}/architecture-issues')
def register(project_id:int, approval:Approval):
    original=get_issues(project_id)
    result=build_plan(project_id,original)
    if result['approval_fingerprint']!=approval.fingerprint:
        raise HTTPException(409,'架构台账审批已失效')
    if not result['plan']['issues']:
        raise HTTPException(409,'没有可登记的架构线索')
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        if db.get(ArchitectureIssueLedger,project_id) is not None:
            raise HTTPException(409,'架构补充台账已登记')
        baseline=db.get(ImportedBaseline,project_id)
        ledger=db.get(ImportIssueLedger,project_id)
        if (baseline is None or baseline.fingerprint!=result['plan']['baseline_fingerprint'] or
            ledger is None or ledger.fingerprint!=original['approval_fingerprint'] or
            ledger.issues_json!=canonical(original['plan'])):
            raise HTTPException(409,'基线或原台账已变化')
        db.add(ArchitectureIssueLedger(project_id=project_id,payload=canonical(result['plan']),fingerprint=approval.fingerprint))
        db.add(AuditLog(action='import.architecture_issues_registered',target=str(project_id),detail=approval.fingerprint))
        db.commit()
    return result


@router.get('/{project_id}/architecture-issues')
def get_supplement(project_id:int):
    result=load_supplement(project_id,get_issues(project_id))
    if result is None:
        raise HTTPException(404,'尚未登记架构补充台账')
    return result

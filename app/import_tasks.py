"""Approved remediation task specifications, never executable jobs."""
from fastapi import APIRouter, HTTPException
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, SessionLocal
from .models import AuditLog, Project
from .project_import import ImportedBaseline, canonical, digest, read_baseline
from .import_issues import Approval, get_issues
from .import_architecture_issues import load_supplement
from .import_issue_review import _context

router = APIRouter(prefix='/api/project-inspection/projects')

class ImportTask(Base):
    __tablename__ = 'import_tasks_r24'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    issue_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    review_fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))


def sources(pid):
    baseline, snapshot = read_baseline(pid)
    ledger = get_issues(pid)
    return baseline, snapshot, ledger, load_supplement(pid, ledger)


def context(db, pid, src):
    baseline, snapshot, ledger, supplement = src
    row = db.get(ImportedBaseline, pid)
    project = db.get(Project, pid)
    if (row is None or project is None or row.snapshot != snapshot or
        row.plan_json != canonical(baseline['plan']) or row.fingerprint != baseline['approval_fingerprint'] or
        project.slug != baseline['plan']['slug'] or project.name != baseline['plan']['name']):
        raise HTTPException(409, '源码基线或项目身份已变化')
    return _context(db, pid, ledger, supplement)


def plan(pid, src, issues, histories, issue_id):
    if issue_id not in issues:
        raise HTTPException(404, '未找到本项目的问题')
    history = histories[issue_id]
    if not history or history[-1]['payload']['review']['decision'] != 'confirmed':
        raise HTTPException(409, '仅最新人工确认的问题可生成任务')
    latest = history[-1]
    payload = dict(project_id=pid, baseline_fingerprint=src[0]['approval_fingerprint'],
                   issue=issues[issue_id], review_fingerprint=latest['fingerprint'],
                   review=latest['payload']['review'], state='approved_specification_only',
                   execution_allowed=False, closed=False)
    return {'plan':payload,'approval_fingerprint':digest(canonical(payload).encode())}

@router.get('/{pid}/remediation-tasks/{issue_id}/preview')
def preview(pid:int, issue_id:str):
    src = sources(pid)
    with SessionLocal() as db:
        issues, histories, _ = context(db,pid,src)
        return plan(pid,src,issues,histories,issue_id)

@router.post('/{pid}/remediation-tasks/{issue_id}')
def register(pid:int, issue_id:str, approval:Approval):
    src = sources(pid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        issues,histories,_ = context(db,pid,src)
        result = plan(pid,src,issues,histories,issue_id)
        if approval.fingerprint != result['approval_fingerprint']:
            raise HTTPException(409,'任务审批已失效')
        payload=result['plan']; rev=payload['review_fingerprint']
        if db.get(ImportTask,(pid,issue_id,rev)) is not None:
            raise HTTPException(409,'此复核版本已登记任务')
        db.add(ImportTask(project_id=pid,issue_id=issue_id,review_fingerprint=rev,payload=canonical(payload),fingerprint=approval.fingerprint))
        db.add(AuditLog(action='import.remediation_task_registered',target=str(pid),detail=approval.fingerprint))
        db.commit()
        return result

def list_tasks_in_session(db, pid, src):
    """Validate all task records using the caller's transaction."""
    issues,histories,_=context(db,pid,src)
    rows=db.scalars(select(ImportTask).where(ImportTask.project_id==pid).order_by(ImportTask.issue_id,ImportTask.review_fingerprint)).all()
    results=[]
    for row in rows:
        history=histories.get(row.issue_id,[])
        match=[i for i,h in enumerate(history) if h['fingerprint']==row.review_fingerprint]
        if len(match)!=1:
            raise HTTPException(409,'任务复核来源异常')
        n=match[0]
        expected=plan(pid,src,issues,{row.issue_id:history[:n+1]},row.issue_id)
        if row.payload!=canonical(expected['plan']) or row.fingerprint!=expected['approval_fingerprint']:
            raise HTTPException(409,'任务完整性异常')
        results.append({**expected,'current':n==len(history)-1,'execution_allowed':False})
    return {'project_id':pid,'tasks':results,'execution_allowed':False}

@router.get('/{pid}/remediation-tasks')
def list_tasks(pid:int):
    src=sources(pid)
    with SessionLocal() as db:
        return list_tasks_in_session(db,pid,src)

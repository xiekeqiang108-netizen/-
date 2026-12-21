"""Review-only snapshots in the primary UDF transaction (R02)."""
from sqlalchemy import ForeignKey, LargeBinary, String, select, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.exc import IntegrityError, OperationalError
from fastapi import HTTPException
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources, list_tasks_in_session
from .workspace import Workspace, sha, inventory
from .remediation_control import active_epoch, bind_approval, guard_standalone_save

from .snapshot_records import PrimarySnapshot, BoundReview, validate

def operation(pid, issue, kind, candidate=None, approval=None, revision=None):
    # Validate sources before lock; recheck exact baseline, ledgers and reviews under lock.
    src = sources(pid)
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            rows = list_tasks_in_session(db, pid, src)['tasks']
            review = BoundReview(pid, rows, src[1]); project = str(pid)
            binding, baseline = review.binding(project, issue, 'owner')
            if kind in ('preview', 'save'):
                epoch=active_epoch(db,pid,issue)
                result = review.preview(project, issue, 'owner', src[1], candidate)
                result['approval']=bind_approval(result['approval'],epoch)
                if kind == 'save':
                    guard_standalone_save(db,pid,issue,binding,baseline)
                    if approval != result['approval']:
                        raise ValueError('stale approval')
                    db.add(PrimarySnapshot(project_id=pid, task=issue, binding=binding, revision=result['revision'], baseline=baseline, snapshot=candidate, actor='owner'))
                    db.add(AuditLog(action='import.workspace_saved_r25', target=str(pid), detail=result['approval']))
                    db.commit()
                    result['saved'] = True
                return result
            if kind == 'list':
                items = db.scalars(select(PrimarySnapshot).where(PrimarySnapshot.project_id == pid, PrimarySnapshot.task == issue, PrimarySnapshot.binding == binding).order_by(PrimarySnapshot.revision)).all()
                result = []
                for row in items:
                    validate(row, baseline)
                    result.append(dict(revision=row.revision, baseline=row.baseline, size_bytes=len(row.snapshot), actor=row.actor, execution_allowed=False))
                return dict(project_id=pid, issue_id=issue, baseline=baseline, revisions=result, execution_allowed=False)
            if kind == 'read':
                row = db.get(PrimarySnapshot, (pid, issue, binding, revision))
                validate(row, baseline)
                return row.snapshot
            raise ValueError('unknown operation')
    except IntegrityError:
        raise HTTPException(409, '候选工作区记录冲突') from None
    except OperationalError as exc:
        if 'locked' in str(exc.orig).lower() or 'busy' in str(exc.orig).lower():
            raise HTTPException(409, '数据库正忙，请重新预览后重试') from None
        raise


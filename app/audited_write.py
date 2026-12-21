"""Transaction boundary for database-only operations in an endpoint-owned session."""
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from .models import AuditLog


@contextmanager
def audited(db, action, project_id, *, duplicate=None):
    """Stage the business changes, then write exactly one receipt in the same commit."""
    receipt = AuditLog(action=action, target="", detail=f"project={project_id}")
    try:
        yield receipt
        if not receipt.target:
            raise ValueError("Missing audit target")
        db.add(receipt)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if duplicate and str(exc.orig) == "UNIQUE constraint failed: " + duplicate[0]:
            raise HTTPException(409, duplicate[1]) from None
        raise
    except BaseException:
        db.rollback()
        raise


def save_record(db, row, action, project_id, *, duplicate=None, detail="", target=None):
    with audited(db, action, project_id, duplicate=duplicate) as receipt:
        db.add(row)
        db.flush()
        receipt.target = str(row.id if target is None else target)
        receipt.detail += f" record={row.id}"
        if detail:
            receipt.detail += " " + detail
    db.refresh(row)


@contextmanager
def decision(db, row, pid, field, expected, changes, action, *, snapshot=(), target=None):
    """Apply an explicit transition only to the version read by this request."""
    cls = type(row)
    with audited(db, action, pid) as receipt:
        receipt.target = str(row.id if target is None else target)
        receipt.detail += f" record={row.id}"
        receipt.detail += f" decision={changes[field]}"
        changed = db.execute(update(cls).where(
            cls.id == row.id, cls.project_id == pid, getattr(cls, field) == expected,
            *(getattr(cls, key) == getattr(row, key) for key in snapshot)
        ).values(**changes))
        if changed.rowcount != 1:
            raise HTTPException(409, "记录已变更或已处理，请刷新后核对。")
        yield receipt
    db.refresh(row)

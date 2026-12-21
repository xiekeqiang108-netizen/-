"""Read model attempt history without importing model execution."""

import json
from fastapi import HTTPException
from sqlalchemy import ForeignKey, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base
from ..models import AuditLog
from ..project_import import canonical
from .workspace import sha

TTL = 300


class ModelAttempt(Base):
    __tablename__ = "repair_model_attempts_r06c"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    issue: Mapped[str] = mapped_column(String(64))
    plan: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    reserved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    receipt: Mapped[str | None] = mapped_column(Text, nullable=True)


def digest(obj):
    return sha(canonical(obj).encode())


def load(db, pid, issue, ident):
    row = db.get(ModelAttempt, ident)
    if row is None or row.project_id != pid or row.issue != issue:
        raise HTTPException(404, "未找到本任务模型调用记录")
    try:
        p = json.loads(row.plan)
        if (
            canonical(p) != row.plan
            or digest(p) != row.fingerprint
            or p["id"] != ident
            or p["project_id"] != pid
            or p["issue_id"] != issue
            or p["expires_at"] != p["created_at"] + TTL
            or p["execution_allowed"] is not False
        ):
            raise ValueError()
        actions = db.execute(
            select(AuditLog.action, AuditLog.detail)
            .where(
                AuditLog.target == str(pid),
                AuditLog.action.in_(
                    [
                        "import.repair_model_preview_r06c",
                        "import.repair_model_reserved_r06c",
                        "import.repair_model_finished_r06c",
                    ]
                ),
                AuditLog.detail.startswith(row.fingerprint),
            )
            .order_by(AuditLog.id)
        ).all()
        expected = [("import.repair_model_preview_r06c", row.fingerprint)]
        if row.state != "pending":
            if (
                type(row.reserved_at) is not int
                or not p["created_at"] <= row.reserved_at < p["expires_at"]
            ):
                raise ValueError()
            expected.append(
                (
                    "import.repair_model_reserved_r06c",
                    row.fingerprint + ":" + str(row.reserved_at),
                )
            )
        elif row.reserved_at is not None:
            raise ValueError()
        if row.state not in ("pending", "reserved"):
            receipt = json.loads(row.receipt)
            if (
                canonical(receipt) != row.receipt
                or receipt["state"] != row.state
                or receipt["attempt_id"] != ident
                or row.state not in ("success", "invalid", "stale", "unknown")
            ):
                raise ValueError()
            expected.append(
                (
                    "import.repair_model_finished_r06c",
                    row.fingerprint + ":" + digest(receipt),
                )
            )
        elif row.receipt is not None:
            raise ValueError()
        if [tuple(a) for a in actions] != expected:
            raise ValueError()
        return row, p
    except (ValueError, TypeError, KeyError):
        raise HTTPException(409, "模型调用记录完整性异常") from None

"""Validate iteration snapshots and receipts independently of write routes."""

import json
from fastapi import HTTPException
from sqlalchemy import ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base
from ..models import AuditLog
from ..project_import import canonical
from .snapshot_records import PrimarySnapshot, validate
from .workspace import HEX, sha

MAX_STEPS = 20
ACTION = "import.repair_iteration_r06d"


class IterationChain(Base):
    __tablename__ = "repair_iteration_chain_r06d"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    task: Mapped[str] = mapped_column(String(64), primary_key=True)
    binding: Mapped[str] = mapped_column(String(64), primary_key=True)
    history: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))


def digest(pid, issue, binding, history):
    return sha(canonical(["r06d-chain-v1", pid, issue, binding, history]).encode())


def snapshot(db, pid, issue, binding, baseline, revision):
    row = db.get(PrimarySnapshot, (pid, issue, binding, revision))
    validate(row, baseline)
    return row.snapshot


def history_for(db, pid, issue, binding, baseline):
    row = db.get(IterationChain, (pid, issue, binding))
    # Audit count and exact ordered digests guard accidental tail deletion; not a signature.
    target = f"{pid}:{issue}:{binding}"
    audits = db.scalars(
        select(AuditLog.detail)
        .where(AuditLog.action == ACTION, AuditLog.target == target)
        .order_by(AuditLog.id)
    ).all()
    if row is None:
        if audits:
            raise ValueError("迭代历史缺失")
        return None, [], target
    try:
        if len(row.history) > 24000:
            raise ValueError("迭代历史超限")
        history = json.loads(row.history)
        if not isinstance(history, list) or not 1 <= len(history) <= MAX_STEPS:
            raise ValueError("无效迭代历史")
        if row.history != canonical(history) or row.fingerprint != digest(
            pid, issue, binding, history
        ):
            raise ValueError("迭代历史指纹不匹配")
        prev = None
        seen = set()
        expected = []
        for i, link in enumerate(history):
            if (
                not isinstance(link, dict)
                or set(link)
                not in (
                    {"parent", "revision", "approval"},
                    {"parent", "revision", "approval", "model_receipt"},
                )
                or any(
                    not isinstance(link[k], str) or not HEX.fullmatch(link[k])
                    for k in ("parent", "revision", "approval")
                )
            ):
                raise ValueError("无效版本链")
            if "model_receipt" in link:
                verify_history_receipt(db, pid, issue, link)
            if i == 0:
                snapshot(db, pid, issue, binding, baseline, link["parent"])
                seen.add(link["parent"])
            elif link["parent"] != prev:
                raise ValueError("版本链断裂")
            if link["revision"] in seen:
                raise ValueError("版本链重复")
            snapshot(db, pid, issue, binding, baseline, link["revision"])
            seen.add(link["revision"])
            prev = link["revision"]
            expected.append(digest(pid, issue, binding, history[: i + 1]))
        if audits != expected:
            raise ValueError("迭代审计历史不一致")
    except (TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("无效迭代历史") from exc
    return row, history, target


def verify_history_receipt(db, pid, issue, link):
    from .repair_records import load, digest

    ref = link["model_receipt"]
    if (
        not isinstance(ref, dict)
        or set(ref) != {"attempt_id", "plan_fingerprint", "receipt_fingerprint"}
        or any(not isinstance(v, str) or not HEX.fullmatch(v) for v in ref.values())
    ):
        raise ValueError("无效历史模型回执")
    try:
        row, plan = load(db, pid, issue, ref["attempt_id"])
    except HTTPException as exc:
        raise ValueError("历史模型回执缺失或损坏") from exc
    if (
        row.state != "success"
        or plan.get("parent_revision") != link["parent"]
        or row.fingerprint != ref["plan_fingerprint"]
        or digest(json.loads(row.receipt)) != ref["receipt_fingerprint"]
    ):
        raise ValueError("历史模型回执指纹不一致")
    audits = db.scalars(
        select(AuditLog.detail).where(
            AuditLog.action == "import.repair_model_iteration_used_r06e",
            AuditLog.target == row.id,
        )
    ).all()
    if audits != [
        canonical(
            dict(receipt=ref, revision=link["revision"], approval=link["approval"])
        )
    ]:
        raise ValueError("历史模型回执使用记录不一致")

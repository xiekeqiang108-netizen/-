"""Shared persistence models. No handlers or scheduler startup."""

import hashlib
import json

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class QueueEntry(Base):
    __tablename__ = "coordinator_queue"
    workflow_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_runs.id"), primary_key=True
    )
    priority: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(String(24), default="queued")


class Schedule(Base):
    __tablename__ = "scheduler_v31"
    workflow_id: Mapped[int] = mapped_column(
        ForeignKey("coordinator_queue.workflow_id"), primary_key=True
    )
    profile_id: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(24), default="ready")
    claimed_at: Mapped[int] = mapped_column(Integer, default=0)


class AutoFlow(Base):
    __tablename__ = "autoflow_v41"
    workflow_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_runs.id"), primary_key=True
    )
    profile_id: Mapped[int]
    profile_hash: Mapped[str]
    state: Mapped[str] = mapped_column(default="ready")


def profile_hash(p):
    return hashlib.sha256(
        json.dumps([p.provider, p.base_url, p.model, p.api_key_env]).encode()
    ).hexdigest()

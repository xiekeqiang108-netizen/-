"""Knowledge records shared by review and learning."""

from fastapi import HTTPException
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .models import Project


class Knowledge(Base):
    __tablename__ = "knowledge_v26"
    __table_args__ = (UniqueConstraint("previous_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id"), index=True
    )
    previous_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_v26.id"))
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="draft")


def project(db, pid):
    if not db.get(Project, pid):
        raise HTTPException(404, "Project not found")


def serialize(x):
    result = {c.name: getattr(x, c.name) for c in x.__table__.columns}
    if isinstance(x, Knowledge) and x.status == "global_draft":
        result.update(status="draft", global_scope=True)
    return result

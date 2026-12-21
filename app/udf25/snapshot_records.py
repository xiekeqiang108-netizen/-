"""Snapshot data and validation without write operations."""

from sqlalchemy import ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base
from .workspace import Workspace, sha, inventory


class PrimarySnapshot(Base):
    __tablename__ = "candidate_workspace_r25"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    task: Mapped[str] = mapped_column(String(64), primary_key=True)
    binding: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[str] = mapped_column(String(64), primary_key=True)
    baseline: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)
    actor: Mapped[str] = mapped_column(String(32))


class BoundReview:
    """Reuse candidate validation without opening its independent DB."""

    binding = Workspace.binding
    preview = Workspace.preview

    def __init__(self, pid, rows, baseline):
        self.pid, self.rows, self.baseline = pid, rows, baseline

    def authorize(self, actor, project, operation):
        return (
            actor == "owner"
            and project == str(self.pid)
            and operation == "workspace_review"
        )

    def resolve(self, project, task):
        matches = [
            r
            for r in self.rows
            if r["current"] is True and r["plan"]["issue"]["issue_id"] == task
        ]
        if len(matches) != 1:
            return None
        row = matches[0]
        plan = row["plan"]
        return dict(
            project=project,
            task=task,
            current=row["current"],
            execution_allowed=row["execution_allowed"],
            closed=plan["closed"],
            baseline=sha(self.baseline),
            review=plan["review_fingerprint"],
            spec=row["approval_fingerprint"],
        )


def validate(row, baseline):
    if (
        row is None
        or row.baseline != baseline
        or sha(row.snapshot) != row.revision
        or row.actor != "owner"
    ):
        raise ValueError("missing or invalid snapshot")
    inventory(row.snapshot)

import json

from fastapi import HTTPException
from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .feedback import Feedback
from .knowledge import Knowledge
from .learning import Lesson, evidence, valid_source
from .quality import digest
from .strategy_hash import fingerprint

GUIDANCE = (
    "Review the applicability of prior lessons against the current requirements. "
    "Use independent regression tests to compare outcomes. "
    "Do not weaken acceptance criteria or treat feedback as proof of causation."
)


class StrategyOrigin(Base):
    __tablename__ = "strategy_origins_integrity"
    strategy_id: Mapped[int] = mapped_column(
        ForeignKey("strategies_v64.id"), primary_key=True
    )
    snapshot: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str]


def require_valid_origin(db, s):
    """Revalidate all stored dependencies before approval, activation, experiment or use.
    Historical generated strategies without provenance fail closed. No deletion.
    """
    seen = set()
    while True:
        if s.id in seen or len(seen) >= 64:
            raise HTTPException(409, "Strategy origin chain invalid")
        seen.add(s.id)
        row = db.get(StrategyOrigin, s.id)
        if not row:
            if GUIDANCE in s.body:
                raise HTTPException(
                    409, "Legacy generated strategy requires new evidence-bound draft"
                )
            return
        try:
            snap = json.loads(row.snapshot)
            if (
                digest(snap) != row.fingerprint
                or snap["strategy_fingerprint"] != s.fingerprint
                or not snap["findings"]
            ):
                raise ValueError("origin mismatch")
            for item in snap["findings"]:
                lesson = db.get(Lesson, item["lesson_id"])
                if (
                    not lesson
                    or lesson.project_id != s.project_id
                    or lesson.evidence_hash != item["lesson_evidence"]
                    or not valid_source(db, lesson)
                ):
                    raise ValueError("lesson invalid")
                k = (
                    db.get(Knowledge, lesson.knowledge_id)
                    if lesson.knowledge_id
                    else None
                )
                if (
                    not k
                    or k.status != "approved"
                    or k.project_id not in (None, s.project_id)
                ):
                    raise ValueError("knowledge inactive")
                for fid, tid, outcome, h in item["feedback"]:
                    f = db.get(Feedback, fid)
                    if (
                        not f
                        or f.project_id != s.project_id
                        or f.lesson_id != lesson.id
                        or f.test_id != tid
                        or f.outcome != outcome
                        or f.evidence_hash != h
                        or tid == lesson.test_id
                    ):
                        raise ValueError("feedback changed")
                    actual, level = evidence(db, s.project_id, tid)
                    if (
                        actual != h
                        or level != "runner_pass"
                        or f.evidence_level != level
                    ):
                        raise ValueError("feedback invalid")
            parent_id = snap["parent_id"]
            if parent_id is None:
                return
            parent = db.get(type(s), parent_id)
            if (
                not parent
                or parent.project_id != s.project_id
                or parent.role != s.role
                or not parent.approved
                or parent.fingerprint != snap["parent_fingerprint"]
                or parent.fingerprint
                != fingerprint(parent.project_id, parent.role, parent.body)
            ):
                raise ValueError("parent invalid")
            s = parent
        except (ValueError, TypeError, KeyError, HTTPException):
            raise HTTPException(
                409, "Strategy source evidence invalid; review or deactivate"
            ) from None

from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

BLOCK = "Independent AI repair review required"


class RepairModel(Base):
    __tablename__ = "repair_models_v62"
    attempt_id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int]
    identity: Mapped[str]


class AIReview(Base):
    __tablename__ = "ai_reviews_v62"
    proposal_id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    profile_id: Mapped[int]
    approved: Mapped[bool]
    findings: Mapped[str]


def requirement(db, p, attempt, token):
    if not db.get(RepairModel, attempt.id):
        return []  # legacy records
    r = db.get(AIReview, p.id)
    return [] if r and r.approved and r.fingerprint == token else [BLOCK]

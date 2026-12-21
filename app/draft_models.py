from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class DraftCheckpoint(Base):
    __tablename__ = "draft_checkpoints_v98"
    workflow_id: Mapped[int] = mapped_column(primary_key=True)
    step_id: Mapped[int]
    profile_id: Mapped[int]
    profile_hash: Mapped[str]

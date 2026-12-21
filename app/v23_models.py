from sqlalchemy import ForeignKey, Text, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

class RepairAttempt(Base):
    __tablename__ = 'repair_attempts'
    __table_args__ = (UniqueConstraint('root_id','number'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    root_id: Mapped[int] = mapped_column(ForeignKey('execution_proposals.id'))
    parent_id: Mapped[int] = mapped_column(ForeignKey('execution_proposals.id'))
    child_id: Mapped[int | None] = mapped_column(ForeignKey('execution_proposals.id'), nullable=True)
    number: Mapped[int]
    status: Mapped[str] = mapped_column(String(40), default='running')
    report: Mapped[str] = mapped_column(Text, default='')

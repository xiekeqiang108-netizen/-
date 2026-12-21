"""Human-attributed lesson outcomes, scoped to the consuming project."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import ForeignKey, String, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .knowledge import Knowledge, project, serialize
from .learning import Lesson, evidence, valid_source

class Feedback(Base):
    __tablename__ = 'feedback_v56'
    __table_args__ = (UniqueConstraint('project_id','lesson_id','test_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    lesson_id: Mapped[int] = mapped_column(ForeignKey('lessons_v35.id'))
    test_id: Mapped[int] = mapped_column(ForeignKey('test_runs.id'))
    outcome: Mapped[str] = mapped_column(String(20))
    evidence_hash: Mapped[str] = mapped_column(String(64))
    evidence_level: Mapped[str] = mapped_column(String(40))

class Outcome(BaseModel):
    test_id: int
    outcome: Literal['helpful','unhelpful','uncertain']

router = APIRouter(prefix='/api/v56/projects/{pid}/lessons/{lid}/feedback')

def accessible(db,pid,lid):
    project(db,pid)
    x=db.get(Lesson,lid)
    k=db.get(Knowledge,x.knowledge_id) if x and x.knowledge_id else None
    if not x or not k or k.project_id not in (None,pid):
        raise HTTPException(404,'Lesson not found')
    return x,k

@router.post('')
def record(pid:int,lid:int,data:Outcome,db:Session=Depends(get_db)):
    x,k=accessible(db,pid,lid)
    if not valid_source(db,x) or k.status!='approved' or data.test_id==x.test_id:
        raise HTTPException(409,'Requires active lesson and independent test')
    h,level=evidence(db,pid,data.test_id)
    f=Feedback(project_id=pid,lesson_id=lid,test_id=data.test_id,outcome=data.outcome,evidence_hash=h,evidence_level=level)
    db.add(f)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409,'Duplicate feedback')
    db.refresh(f); return serialize(f)

@router.get('')
def summary(pid:int,lid:int,db:Session=Depends(get_db)):
    x,k=accessible(db,pid,lid)
    counts=dict(helpful=0,unhelpful=0,uncertain=0)
    verified=0; stale=0
    for f in db.scalars(select(Feedback).where(Feedback.project_id==pid,Feedback.lesson_id==lid)):
        try: h,level=evidence(db,pid,f.test_id)
        except HTTPException:
            stale+=1; continue
        if h!=f.evidence_hash or level!=f.evidence_level:
            stale+=1; continue
        counts[f.outcome]+=1
        verified+=int(level=='runner_pass')
    active=valid_source(db,x) and k.status=='approved'
    recommendation='inactive' if not active else ('review' if counts['unhelpful']>=2 and counts['unhelpful']>counts['helpful'] else 'collect_evidence')
    return {'counts':counts,'runner_pass_count':verified,'stale_count':stale,'recommendation':recommendation,'human_attributed':True,'active':active}

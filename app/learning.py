"""Evidence-linked learning drafts. Never promote raw logs or model output automatically."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .knowledge_records import Knowledge, project, serialize
from .quality import QualityEvidence, digest
from .v20_models import TestRun, ExecutionProposal

class Lesson(Base):
    __tablename__ = 'lessons_v35'
    __table_args__ = (UniqueConstraint('project_id','fingerprint'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'))
    test_id: Mapped[int] = mapped_column(ForeignKey('test_runs.id'))
    fingerprint: Mapped[str] = mapped_column(String(64))
    evidence_hash: Mapped[str] = mapped_column(String(64))
    evidence_level: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='draft')
    knowledge_id: Mapped[int | None] = mapped_column(ForeignKey('knowledge_v26.id'))

class Draft(BaseModel):
    test_id: int
    title: str = Field(min_length=1,max_length=200)
    body: str = Field(min_length=1,max_length=6000)

class Approval(BaseModel):
    fingerprint: str
    global_scope: bool = False

router = APIRouter(prefix='/api/v35/projects/{pid}/lessons')

def evidence(db,pid,tid):
    t=db.get(TestRun,tid)
    if not t or t.project_id!=pid: raise HTTPException(404,'Test not found')
    if t.status not in ('passed','failed'): raise HTTPException(409,'Test not completed')
    e=db.scalar(select(QualityEvidence).where(QualityEvidence.test_id==tid))
    p=db.get(ExecutionProposal,t.proposal_id) if t.proposal_id else None
    verified=bool(e and p and p.project_id==pid and e.proposal_id==p.id and e.patch_fingerprint==digest(p.patch_text) and t.status=='passed' and t.exit_code==0)
    return digest({'test':serialize(t)|{'created_at':str(t.created_at)},'evidence':serialize(e) if e else None}), 'runner_pass' if verified else 'unverified'

def valid_source(db, lesson, evidence_fn=None):
    """A historic observation is usable only while its exact evidence still agrees."""
    if lesson.status != 'approved':
        return False
    try:
        h, level = (evidence_fn or evidence)(db, lesson.project_id, lesson.test_id)
    except HTTPException:
        return False
    return h == lesson.evidence_hash and level == lesson.evidence_level

@router.post('')
def create(pid:int,data:Draft,db:Session=Depends(get_db)):
    project(db,pid)
    h,level=evidence(db,pid,data.test_id)
    title,body=data.title.strip(),data.body.strip()
    if not title or not body: raise HTTPException(422,'Empty lesson')
    f=digest([title.casefold(), ' '.join(body.split()).casefold()])
    x=Lesson(project_id=pid,test_id=data.test_id,title=title,body=body,fingerprint=f,evidence_hash=h,evidence_level=level)
    db.add(x)
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409,'Duplicate lesson')
    db.refresh(x); return serialize(x)

@router.get('')
def listing(pid:int,db:Session=Depends(get_db)):
    project(db,pid)
    return [serialize(x) for x in db.scalars(select(Lesson).where(Lesson.project_id==pid).order_by(Lesson.id.desc()).limit(100))]

def get(db,pid,lid):
    x=db.get(Lesson,lid)
    if not x or x.project_id!=pid: raise HTTPException(404,'Lesson not found')
    return x

@router.post('/{lid}/approve')
def approve(pid:int,lid:int,data:Approval,db:Session=Depends(get_db)):
    x=get(db,pid,lid)
    h,level=evidence(db,pid,x.test_id)
    if x.fingerprint!=data.fingerprint or h!=x.evidence_hash or level!=x.evidence_level: raise HTTPException(409,'Evidence changed')
    if data.global_scope and level!='runner_pass': raise HTTPException(409,'Global sharing requires runner evidence')
    if db.execute(update(Lesson).where(Lesson.id==lid,Lesson.status=='draft').values(status='approved')).rowcount!=1: raise HTTPException(409,'Not draft')
    k=Knowledge(project_id=None if data.global_scope else pid,kind='practice',title=x.title,body=f'Human-reviewed lesson; evidence level: {level}. Test success does not prove this interpretation.\n{x.body}',source=f'lesson:{lid};test:{x.test_id};sha256:{h}',status='approved')
    db.add(k); db.flush(); x.knowledge_id=k.id; db.commit(); return serialize(x)

@router.post('/{lid}/withdraw')
def withdraw(pid:int,lid:int,db:Session=Depends(get_db)):
    x=get(db,pid,lid)
    if db.execute(update(Lesson).where(Lesson.id==lid,Lesson.status.in_(['draft','approved'])).values(status='withdrawn')).rowcount!=1: raise HTTPException(409,'Already withdrawn')
    if x.knowledge_id:
        k=db.get(Knowledge,x.knowledge_id)
        if k: k.status='withdrawn'
    db.commit(); return serialize(x)

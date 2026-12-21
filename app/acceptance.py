from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import Project, Requirement, Task, AuditLog
from .v20_models import TestRun, ExecutionProposal
from .quality import QualityEvidence, digest

router = APIRouter(prefix='/api/projects/{pid}/acceptance')
class Criterion(Base):
    __tablename__='acceptance_criteria'
    id: Mapped[int]=mapped_column(primary_key=True)
    requirement_id: Mapped[int]=mapped_column(ForeignKey('requirements.id'), index=True)
    text: Mapped[str]=mapped_column(Text)
    baseline: Mapped[str]=mapped_column(Text)
    task_id: Mapped[int|None]=mapped_column(ForeignKey('tasks.id'), nullable=True)
class Verdict(Base):
    __tablename__='acceptance_verdicts'
    id: Mapped[int]=mapped_column(primary_key=True)
    criterion_id: Mapped[int]=mapped_column(ForeignKey('acceptance_criteria.id'), index=True)
    passed: Mapped[bool]
    note: Mapped[str]=mapped_column(Text)
    test_id: Mapped[int|None]=mapped_column(ForeignKey('test_runs.id'), nullable=True)
    baseline: Mapped[str]=mapped_column(Text)
class CriterionIn(BaseModel):
    requirement_id:int
    text:str=Field(min_length=5,max_length=4000)
    task_id:int|None=None
class VerdictIn(BaseModel):
    passed:bool
    note:str=Field(min_length=5,max_length=4000)
    test_id:int|None=None

def baseline(r): return digest([r.code,r.title,r.description,r.priority,r.status])
def owned(db, cls, id, pid):
    x=db.get(cls,id)
    if not x or x.project_id!=pid: raise HTTPException(404,'Project resource not found')
    return x

def project(db,pid):
    if not db.get(Project,pid): raise HTTPException(404,'Project not found')

def log(db,pid,action,detail): db.add(AuditLog(action=action,target=str(pid),detail=detail))

@router.post('/criteria')
def create(pid:int,p:CriterionIn,db:Session=Depends(get_db)):
    r=owned(db,Requirement,p.requirement_id,pid)
    if p.task_id is not None: owned(db,Task,p.task_id,pid)
    c=Criterion(requirement_id=r.id,text=p.text,task_id=p.task_id,baseline=baseline(r)); db.add(c); db.flush(); log(db,pid,'acceptance.criterion',str(c.id)); db.commit(); return {'id':c.id}

@router.post('/criteria/{cid}/verdicts')
def decide(pid:int,cid:int,p:VerdictIn,db:Session=Depends(get_db)):
    c=db.get(Criterion,cid)
    if not c: raise HTTPException(404,'Criterion not found')
    r=owned(db,Requirement,c.requirement_id,pid)
    if c.baseline!=baseline(r): raise HTTPException(409,'Requirement changed; create new criterion')
    if p.test_id is not None:
        t=owned(db,TestRun,p.test_id,pid)
        if p.passed and (t.status!='passed' or t.exit_code!=0 or not db.scalar(select(QualityEvidence).where(QualityEvidence.test_id==t.id,QualityEvidence.proposal_id==t.proposal_id))): raise HTTPException(409,'No trusted passing test evidence')
    v=Verdict(criterion_id=cid,passed=p.passed,note=p.note,test_id=p.test_id,baseline=c.baseline); db.add(v); log(db,pid,'acceptance.verdict',str(cid)); db.commit(); return {'id':v.id}

@router.get('')
def report(pid:int,db:Session=Depends(get_db)):
    project(db,pid); rows=[]
    for r in db.scalars(select(Requirement).where(Requirement.project_id==pid).order_by(Requirement.id)):
        cs=[]
        for c in db.scalars(select(Criterion).where(Criterion.requirement_id==r.id).order_by(Criterion.id)):
            vs=list(db.scalars(select(Verdict).where(Verdict.criterion_id==c.id).order_by(Verdict.id)))
            stale=c.baseline!=baseline(r)
            state='stale' if stale else ('passed' if vs[-1].passed else 'failed') if vs else 'pending'
            cs.append({'id':c.id,'text':c.text,'task_id':c.task_id,'state':state,'history':[{'id':v.id,'passed':v.passed,'note':v.note,'test_id':v.test_id} for v in vs]})
        active=[c for c in cs if c['state']!='stale']; accepted=bool(active) and all(c['state']=='passed' for c in active)
        rows.append({'id':r.id,'code':r.code,'title':r.title,'accepted':accepted,'criteria':cs})
    n=sum(r['accepted'] for r in rows)
    return {'total':len(rows),'accepted':n,'percent':round(100*n/len(rows),2) if rows else 0,'requirements':rows,'basis':'manual acceptance records, not deployment verification'}

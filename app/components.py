"""Project-owned immutable Python component drafts and explicit reuse grants.
Never imports, executes, installs or writes component code to a workspace.
"""
import ast
import hashlib
import json
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy import ForeignKey, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import Project

router = APIRouter(prefix='/api/v75/projects/{pid}/components')

class Component(Base):
    __tablename__ = 'components_v75'
    __table_args__ = (UniqueConstraint('project_id','name','version'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str]
    version: Mapped[str]
    source: Mapped[str] = mapped_column(Text)
    dependencies: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str]
    status: Mapped[str] = mapped_column(default='draft')

class Grant(Base):
    __tablename__ = 'component_grants_v75'
    component_id: Mapped[int] = mapped_column(ForeignKey('components_v75.id'), primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    fingerprint: Mapped[str]

class Draft(BaseModel):
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,47}$')
    version: str = Field(pattern=r'^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$')
    source: str = Field(min_length=1,max_length=32000)
    dependencies: list[StrictInt] = Field(default_factory=list,max_length=20)

class Decision(BaseModel):
    fingerprint: str
    approved: StrictBool = False

class Share(Decision):
    target_id: StrictInt

class Preview(BaseModel):
    component_id: StrictInt
    fingerprint: str


def digest(c):
    return hashlib.sha256(json.dumps([c.project_id,c.name,c.version,c.source,json.loads(c.dependencies)],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def project(db,pid):
    if not db.get(Project,pid): raise HTTPException(404,'Unknown project')


def get_owned(db,pid,cid):
    c=db.get(Component,cid)
    if not c or c.project_id!=pid: raise HTTPException(404,'Component not found')
    if digest(c)!=c.fingerprint: raise HTTPException(409,'Component integrity mismatch')
    return c


def view(c):
    return dict(id=c.id,project_id=c.project_id,name=c.name,version=c.version,dependencies=json.loads(c.dependencies),fingerprint=c.fingerprint,status=c.status)


def resolve(db,pid,cid,expected=None):
    """Resolve exact component IDs, checking every transitive grant and hash."""
    done={}; visiting=set(); names=set(); total=0
    def visit(i):
        nonlocal total
        if i in visiting: raise HTTPException(409,'Dependency cycle')
        if i in done: return
        if len(done)+len(visiting)>=50: raise HTTPException(409,'Dependency limit')
        c=db.get(Component,i)
        if not c: raise HTTPException(404,'Component unavailable')
        if c.project_id!=pid:
            g=db.get(Grant,(i,pid))
            if not g or g.fingerprint!=c.fingerprint: raise HTTPException(404,'Component unavailable')
        if c.status!='approved' or digest(c)!=c.fingerprint: raise HTTPException(409,'Component unavailable or changed')
        if i==cid and expected is not None and expected!=c.fingerprint: raise HTTPException(409,'Component changed')
        if c.name in names: raise HTTPException(409,'Conflicting module versions')
        names.add(c.name); visiting.add(i)
        total+=len(c.source.encode())
        if total>256000: raise HTTPException(409,'Bundle too large')
        for dep in json.loads(c.dependencies): visit(dep)
        visiting.remove(i); done[i]=c
    visit(cid)
    return list(done.values())

@router.post('')
def create(pid:int,req:Draft,db:Session=Depends(get_db)):
    project(db,pid)
    if req.name in {'con','prn','aux','nul','__init__','site','builtins'} or re.fullmatch(r'(com|lpt)[1-9]',req.name): raise HTTPException(400,'Reserved module name')
    if not req.source.strip() or len(set(req.dependencies))!=len(req.dependencies): raise HTTPException(400,'Invalid source or dependencies')
    if re.search(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{20,}|(?i:api[_-]?key|password|secret|token)\s*[=:]\s*[\"\'][^\"\'\r\n]{8,}',req.source): raise HTTPException(400,'Possible embedded credential')
    try: ast.parse(req.source)
    except (SyntaxError,ValueError,RecursionError): raise HTTPException(400,'Invalid Python syntax')
    for dep in req.dependencies: resolve(db,pid,dep)
    c=Component(project_id=pid,name=req.name,version=req.version,source=req.source,dependencies=json.dumps(sorted(req.dependencies)),fingerprint='')
    c.fingerprint=digest(c); db.add(c)
    try: db.commit()
    except IntegrityError: db.rollback(); raise HTTPException(409,'Version already exists')
    db.refresh(c); return view(c)

@router.get('')
def listing(pid:int,db:Session=Depends(get_db)):
    project(db,pid)
    return [view(c) for c in db.scalars(select(Component).where(Component.project_id==pid).order_by(Component.id))]

@router.get('/{cid}')
def inspect(pid:int,cid:int,db:Session=Depends(get_db)):
    c=get_owned(db,pid,cid); return {**view(c),'source':c.source}

@router.post('/{cid}/approve')
def approve(pid:int,cid:int,req:Decision,db:Session=Depends(get_db)):
    c=get_owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint or c.status!='draft': raise HTTPException(409,'Matching draft approval required')
    for dep in json.loads(c.dependencies): resolve(db,pid,dep)
    c.status='approved'; db.commit(); return view(c)

@router.post('/{cid}/grant')
def grant(pid:int,cid:int,req:Share,db:Session=Depends(get_db)):
    c=get_owned(db,pid,cid); project(db,req.target_id)
    if not req.approved or c.status!='approved' or req.fingerprint!=c.fingerprint or pid==req.target_id: raise HTTPException(409,'Matching approval required')
    # Transitive dependencies must be authorized independently by their owners.
    for dep in json.loads(c.dependencies): resolve(db,req.target_id,dep)
    db.merge(Grant(component_id=cid,target_id=req.target_id,fingerprint=c.fingerprint)); db.commit(); return {'granted':True}

@router.post('/{cid}/revoke')
def revoke(pid:int,cid:int,req:Share,db:Session=Depends(get_db)):
    c=get_owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint: raise HTTPException(409,'Matching approval required')
    g=db.get(Grant,(cid,req.target_id))
    if g: db.delete(g)
    db.commit(); return {'granted':False}

@router.post('/{cid}/withdraw')
def withdraw(pid:int,cid:int,req:Decision,db:Session=Depends(get_db)):
    c=get_owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint: raise HTTPException(409,'Matching approval required')
    c.status='withdrawn'; db.commit(); return view(c)

@router.post('/preview')
def preview(pid:int,req:Preview,db:Session=Depends(get_db)):
    project(db,pid)
    cs=resolve(db,pid,req.component_id,req.fingerprint)
    return {'status':'draft_only','files':{f'{c.name}.py':c.source for c in cs},'components':[view(c) for c in cs],'executed':False,'workspace_modified':False}

"""Immutable multi-file Python package drafts; no installation or execution."""
import ast
import hashlib
import json
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import ForeignKey, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .components import Decision, Share, Preview, project

router = APIRouter(prefix='/api/v84/projects/{pid}/packages')

class Package(Base):
    __tablename__ = 'component_packages_v84'
    __table_args__ = (UniqueConstraint('project_id','name','version'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str]
    version: Mapped[str]
    files: Mapped[str] = mapped_column(Text)
    dependencies: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str]
    status: Mapped[str] = mapped_column(default='draft')

class PackageGrant(Base):
    __tablename__ = 'package_grants_v84'
    component_id: Mapped[int] = mapped_column(ForeignKey('component_packages_v84.id'), primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    fingerprint: Mapped[str]

class Draft(BaseModel):
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,47}$')
    version: str = Field(pattern=r'^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$')
    files: dict[str,str] = Field(min_length=1,max_length=32)
    dependencies: list[StrictInt] = Field(default_factory=list,max_length=20)

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))

def digest(c):
    return hashlib.sha256(canonical([c.project_id,c.name,c.version,json.loads(c.files),json.loads(c.dependencies)]).encode()).hexdigest()

def validate(name,files):
    reserved = {'con','prn','aux','nul','site','builtins','__pycache__',*(f'com{i}' for i in range(1,10)),*(f'lpt{i}' for i in range(1,10))}
    if name in reserved or f'{name}/__init__.py' not in files:
        raise HTTPException(400,'Package initializer required; reserved names forbidden')
    if len(files)>32 or sum(len(s.encode()) for s in files.values())>128000:
        raise HTTPException(400,'Package size limit')
    modules=set()
    for path,source in files.items():
        parts=path.split('/')
        if len(path)>160 or len(parts)>8 or len(parts)<2 or parts[0]!=name or not path.endswith('.py'):
            raise HTTPException(400,'Invalid package path')
        segments=parts[:-1]+[parts[-1][:-3]]
        if any(not re.fullmatch(r'[a-z_][a-z0-9_]{0,47}',p) or p in reserved for p in segments):
            raise HTTPException(400,'Unsafe package path')
        for j in range(1,len(parts)):
            if '/'.join(parts[:j])+'/__init__.py' not in files:
                raise HTTPException(400,'Missing package initializer')
        module='/'.join(segments)
        if module in modules or module+'/__init__.py' in files:
            raise HTTPException(400,'Module collision')
        modules.add(module)
        if len(source.encode())>32000 or re.search(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{20,}|(?i:api[_-]?key|password|secret|token)\s*[=:]\s*[\"\'][^\"\'\r\n]{8,}',source):
            raise HTTPException(400,'File limit or possible credential')
        try: ast.parse(source)
        except (SyntaxError,ValueError,RecursionError): raise HTTPException(400,'Invalid Python syntax')

def owned(db,pid,cid):
    c=db.get(Package,cid)
    if not c or c.project_id!=pid: raise HTTPException(404,'Package not found')
    if digest(c)!=c.fingerprint: raise HTTPException(409,'Package changed')
    return c

def view(c):
    return dict(id=c.id,project_id=c.project_id,name=c.name,version=c.version,status=c.status,fingerprint=c.fingerprint,dependencies=json.loads(c.dependencies),manifest={p:hashlib.sha256(s.encode()).hexdigest() for p,s in json.loads(c.files).items()})

def resolve(db,pid,ids,expected=None):
    done={}; visiting=set(); names=set(); total=0; count=0
    def visit(cid):
        nonlocal total,count
        if cid in visiting: raise HTTPException(409,'Dependency cycle')
        if cid in done: return
        if len(done)+len(visiting)>=50: raise HTTPException(409,'Dependency limit')
        c=db.get(Package,cid)
        if not c: raise HTTPException(404,'Package unavailable')
        if c.project_id!=pid:
            g=db.get(PackageGrant,(cid,pid))
            if not g or g.fingerprint!=c.fingerprint: raise HTTPException(404,'Package unavailable')
        if c.status!='approved' or digest(c)!=c.fingerprint or (expected and cid in expected and expected[cid]!=c.fingerprint): raise HTTPException(409,'Package unavailable or changed')
        if c.name in names: raise HTTPException(409,'Conflicting package versions')
        names.add(c.name); visiting.add(cid)
        files=json.loads(c.files); total+=sum(len(s.encode()) for s in files.values()); count+=len(files)
        if total>512000 or count>160: raise HTTPException(409,'Bundle limit')
        for dep in json.loads(c.dependencies): visit(dep)
        visiting.remove(cid); done[cid]=c
    for cid in ids: visit(cid)
    return list(done.values())

def check_deps(db,pid,name,ids):
    if len(set(ids))!=len(ids): raise HTTPException(400,'Duplicate dependency')
    if any(c.name==name for c in resolve(db,pid,ids)): raise HTTPException(409,'Conflicting package versions')

@router.post('')
def create(pid:int,req:Draft,db:Session=Depends(get_db)):
    project(db,pid); validate(req.name,req.files); check_deps(db,pid,req.name,req.dependencies)
    c=Package(project_id=pid,name=req.name,version=req.version,files=canonical(req.files),dependencies=canonical(sorted(req.dependencies)),fingerprint='')
    c.fingerprint=digest(c); db.add(c)
    try: db.commit()
    except IntegrityError: db.rollback(); raise HTTPException(409,'Version already exists')
    db.refresh(c); return view(c)

@router.get('')
def listing(pid:int,db:Session=Depends(get_db)):
    project(db,pid); return [view(c) for c in db.scalars(select(Package).where(Package.project_id==pid).order_by(Package.id))]

@router.get('/{cid}')
def inspect(pid:int,cid:int,db:Session=Depends(get_db)):
    c=owned(db,pid,cid); return {**view(c),'files':json.loads(c.files)}

@router.post('/{cid}/approve')
def approve(pid:int,cid:int,req:Decision,db:Session=Depends(get_db)):
    c=owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint or c.status!='draft': raise HTTPException(409,'Matching draft approval required')
    check_deps(db,pid,c.name,json.loads(c.dependencies)); c.status='approved'; db.commit(); return view(c)

@router.post('/{cid}/grant')
def grant(pid:int,cid:int,req:Share,db:Session=Depends(get_db)):
    c=owned(db,pid,cid); project(db,req.target_id)
    if not req.approved or c.status!='approved' or req.fingerprint!=c.fingerprint or pid==req.target_id: raise HTTPException(409,'Matching approval required')
    check_deps(db,req.target_id,c.name,json.loads(c.dependencies))
    db.merge(PackageGrant(component_id=cid,target_id=req.target_id,fingerprint=c.fingerprint)); db.commit(); return {'granted':True}

@router.post('/{cid}/revoke')
def revoke(pid:int,cid:int,req:Share,db:Session=Depends(get_db)):
    c=owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint: raise HTTPException(409,'Matching approval required')
    g=db.get(PackageGrant,(cid,req.target_id))
    if g: db.delete(g)
    db.commit(); return {'granted':False}

@router.post('/{cid}/withdraw')
def withdraw(pid:int,cid:int,req:Decision,db:Session=Depends(get_db)):
    c=owned(db,pid,cid)
    if not req.approved or req.fingerprint!=c.fingerprint: raise HTTPException(409,'Matching approval required')
    c.status='withdrawn'; db.commit(); return view(c)

@router.post('/preview')
def preview(pid:int,req:Preview,db:Session=Depends(get_db)):
    project(db,pid); cs=resolve(db,pid,[req.component_id],{req.component_id:req.fingerprint})
    return {'status':'draft_only','files':{p:s for c in cs for p,s in json.loads(c.files).items()},'packages':[view(c) for c in cs],'executed':False,'workspace_modified':False}

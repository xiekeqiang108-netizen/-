"""Explicit, local-only bridge from approved structured drafts to existing staging."""
import ast
import json
import os
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, ForeignKey
from sqlalchemy.orm import Session, Mapped, mapped_column
from .db import Base, get_db
from .models import Project
from .v20_models import WorkflowRun, WorkflowStep, ExecutionProposal
from .collaboration import Handoff, StructuredRun, fingerprint, validate
from .quality import protected, IGNORE, digest

router = APIRouter(prefix='/api/v34/projects/{pid}')
class Bridge(Base):
    __tablename__ = 'proposal_bridge_v34'
    workflow_id: Mapped[int] = mapped_column(ForeignKey('workflow_runs.id'), primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey('execution_proposals.id'), unique=True)
    fingerprint: Mapped[str]
class Confirm(BaseModel):
    fingerprint: str

def index(root):
    result=[]
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and not d.startswith('.'))
        for name in dirs+files:
            p=Path(base)/name
            if p.is_symlink() or getattr(p,'is_junction',lambda:False)(): raise ValueError('Linked path')
        for name in sorted(files):
            p=Path(base)/name
            if p.suffix != '.py' or p.stat().st_size>128000: continue
            if len(result)>=200: raise ValueError('Index limit exceeded')
            if not p.is_file(): raise ValueError('Not a regular file')
            rel=p.relative_to(root).as_posix()
            try:
                tree=ast.parse(p.read_text(encoding='utf-8'))
                imports=[a.name for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names]
                imports += ['.'*n.level+(n.module or '') for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
                symbols=[n.name for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))]
                result.append({'path':rel,'imports':imports[:100],'symbols':symbols[:100],'protected':protected(rel)})
            except (SyntaxError,UnicodeError): result.append({'path':rel,'parse_error':True})
    return result

@router.get('/index')
def code_index(pid:int,db:Session=Depends(get_db)):
    from .workspace_access import _project_workspace
    p=db.get(Project,pid)
    if not p: raise HTTPException(404,'Project missing')
    try: return index(_project_workspace(p))
    except (ValueError,OSError) as e: raise HTTPException(409,str(e))

def candidate(db,pid,wid):
    from .baseline import verify
    verify(db,wid)
    from .workspace_access import _validate_patch_paths
    run=db.get(WorkflowRun,wid)
    if not run or run.project_id!=pid: raise HTTPException(404,'Workflow missing')
    if not db.get(StructuredRun,wid): raise HTTPException(409,'Structured workflow required')
    steps=list(db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id==wid).order_by(WorkflowStep.id)))
    if [s.role_code for s in steps]!=['analyst','architect','pm','developer','tester','reviewer']: raise HTTPException(409,'Unexpected roles')
    parents=[]; artifacts={}
    for s in steps:
        h=db.get(Handoff,s.id)
        if s.status!='completed' or not h or h.state!='approved' or fingerprint(h.body)!=h.fingerprint: raise HTTPException(409,'Incomplete or unapproved handoff')
        body=json.loads(h.body)
        if body['parents']!=parents or body['role']!=s.role_code: raise HTTPException(409,'Invalid lineage')
        artifacts[s.role_code]=validate(s.role_code,json.dumps(body['artifact']))
        parents.append({'step_id':s.id,'fingerprint':h.fingerprint})
    if artifacts['reviewer']['blockers']: raise HTTPException(409,'Reviewer blockers')
    patch=artifacts['developer']['patch']; paths=_validate_patch_paths(patch)
    if any(protected(p) for p in paths): raise HTTPException(409,'Protected path')
    return patch,paths,digest([pid,wid,parents,patch])

@router.get('/workflows/{wid}/proposal-preview')
def preview(pid:int,wid:int,db:Session=Depends(get_db)):
    patch,paths,token=candidate(db,pid,wid)
    return {'patch':patch,'paths':paths,'fingerprint':token,'test_evidence':False}

@router.post('/workflows/{wid}/proposal')
def create(pid:int,wid:int,p:Confirm,db:Session=Depends(get_db)):
    from sqlalchemy.exc import IntegrityError
    patch,paths,token=candidate(db,pid,wid)
    if p.fingerprint!=token: raise HTTPException(409,'Fingerprint mismatch')
    old=db.get(Bridge,wid)
    if old:
        if old.fingerprint!=token: raise HTTPException(409,'Existing bridge differs')
        return {'proposal_id':old.proposal_id,'status':'existing'}
    proposal=ExecutionProposal(project_id=pid,workflow_id=wid,title='Structured developer proposal',summary='Requires staging and real tests',patch_text=patch,status='pending')
    try:
        db.add(proposal); db.flush(); db.add(Bridge(workflow_id=wid,proposal_id=proposal.id,fingerprint=token)); db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409,'Concurrent proposal creation')
    return {'proposal_id':proposal.id,'status':'pending'}

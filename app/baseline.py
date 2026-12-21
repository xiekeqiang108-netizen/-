"""Explicit approved requirement snapshot and atomic structured workflow creation."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .interview import Interview, lookup, hash_body, report
from .v20_models import WorkflowRun, WorkflowStep
from .collaboration import StructuredRun
import json
router=APIRouter(prefix='/api/v40/projects/{pid}')
class BaselineRun(Base):
    __tablename__='baseline_runs_v40'
    workflow_id: Mapped[int]=mapped_column(ForeignKey('workflow_runs.id'),primary_key=True)
    interview_id: Mapped[int]=mapped_column(ForeignKey('interviews_v33.id'))
    fingerprint: Mapped[str]
class Start(BaseModel):
    interview_id:int
    fingerprint:str
    title:str=Field(min_length=2,max_length=200)

def verify(db,wid):
    from .import_issues import require_development
    workflow = db.get(WorkflowRun,wid)
    if workflow is not None: require_development(db,workflow.project_id)
    binding=db.get(BaselineRun,wid)
    if not binding: return
    run=db.get(WorkflowRun,wid)
    req=db.get(Interview,binding.interview_id)
    if not req or req.project_id!=run.project_id or req.state!='approved' or req.fingerprint!=binding.fingerprint or hash_body(req.body)!=binding.fingerprint or run.input_text!=req.body:
        raise HTTPException(409,'Invalid requirement baseline')

@router.post('/workflows')
def start(pid:int,p:Start,db:Session=Depends(get_db)):
    from .import_issues import require_development
    require_development(db,pid)
    from .default_roles import ensure_v20_roles
    req=lookup(db,pid,p.interview_id)
    if req.state!='approved' or req.fingerprint!=p.fingerprint or hash_body(req.body)!=p.fingerprint or report(json.loads(req.body)):
        raise HTTPException(409,'Approved complete baseline required')
    ensure_v20_roles(db)
    run=WorkflowRun(project_id=pid,title=p.title,input_text=req.body,status='in_progress')
    db.add(run); db.flush()
    for role,task in [('analyst','需求分析'),('architect','架构设计'),('pm','任务与验收计划'),('developer','代码补丁草案'),('tester','测试计划，不得声称已执行'),('reviewer','安全与质量审查')]:
        db.add(WorkflowStep(workflow_id=run.id,role_code=role,title=task,instructions=task,input_text=req.body,status='pending'))
    db.add(StructuredRun(workflow_id=run.id)); db.add(BaselineRun(workflow_id=run.id,interview_id=req.id,fingerprint=req.fingerprint)); db.commit()
    return {'workflow_id':run.id,'interview_id':req.id,'fingerprint':req.fingerprint}
@router.get('/workflows')
def listing(pid:int,db:Session=Depends(get_db)):
    return [{'workflow_id':b.workflow_id,'interview_id':b.interview_id,'fingerprint':b.fingerprint} for b in db.scalars(select(BaselineRun).join(WorkflowRun).where(WorkflowRun.project_id==pid))]

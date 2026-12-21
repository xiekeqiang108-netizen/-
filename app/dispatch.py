"""Local-only, explicitly approved, pinned per-role dispatch plans."""
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, Text, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import AIProfile
from .routing import ModelCapability, Capability, identity
from .evaluation import Evaluation
from .workflow_models import AutoFlow, profile_hash
from .baseline import BaselineRun, verify
from .v20_models import WorkflowRun, WorkflowStep
from .model_gateway import local_endpoint
from .project_policy import authorize_project
from .secret_policy import credential
router=APIRouter(prefix='/api/v63')
TASKS={'analyst':'requirements','architect':'architecture','pm':'requirements','developer':'coding','tester':'coding','reviewer':'review'}
class DispatchPlan(Base):
    __tablename__='dispatch_v63'
    workflow_id: Mapped[int]=mapped_column(ForeignKey('workflow_runs.id'),primary_key=True)
    body: Mapped[str]=mapped_column(Text)
class Request(BaseModel):
    minimum_rating:int=Field(default=3,ge=1,le=5)
    minimum_passed:int=Field(default=3,ge=0,le=3)
    approved:bool=False

def eligible(db,p,pid):
    if not p or not local_endpoint(p.base_url): raise ValueError('Local profile required')
    credential(p); authorize_project(p,pid,True)

def plan(db,wid,req):
    run=db.get(WorkflowRun,wid)
    if not run or not db.get(BaselineRun,wid): raise HTTPException(404,'Baseline missing')
    verify(db,wid)
    result={}
    for role,task in TASKS.items():
        choices=[]
        for c in db.scalars(select(ModelCapability)):
            p=db.get(AIProfile,c.profile_id)
            try:
                eligible(db,p,run.project_id)
                if c.identity!=identity(p): continue
                cfg=Capability.model_validate_json(c.config)
                if task not in cfg.tasks or cfg.rating<req.minimum_rating: continue
                ev=db.scalar(select(Evaluation).where(Evaluation.profile_id==p.id).order_by(Evaluation.id.desc()).limit(1))
                score=0
                if ev and ev.identity==identity(p):
                    report=json.loads(ev.report)
                    if report['suite']=='fixed-json-v1' and report['total']==3: score=report['passed']
                if score<req.minimum_passed: continue
                choices.append((-score,-cfg.rating,p.id,profile_hash(p)))
            except (ValueError,KeyError,TypeError): continue
        if not choices: raise HTTPException(409,'No eligible local model for '+role)
        score,rating,pid,h=min(choices)
        result[role]={'profile_id':pid,'hash':h,'passed':-score,'rating':-rating}
    return result

@router.post('/workflows/{wid}/preview')
def preview(wid:int,req:Request,db:Session=Depends(get_db)):
    return plan(db,wid,req)

class Approval(Request):
    expected:dict
@router.post('/workflows/{wid}/authorize')
def authorize(wid:int,req:Approval,db:Session=Depends(get_db)):
    if not req.approved: raise HTTPException(403,'Explicit approval required')
    result=plan(db,wid,req)
    if result!=req.expected: raise HTTPException(409,'Plan changed')
    if db.get(AutoFlow,wid) or db.scalar(select(WorkflowStep.id).where(WorkflowStep.workflow_id==wid,WorkflowStep.status!='pending')): raise HTTPException(409,'Only new workflow')
    first=result['analyst']
    db.add(AutoFlow(workflow_id=wid,profile_id=first['profile_id'],profile_hash=first['hash']))
    db.add(DispatchPlan(workflow_id=wid,body=json.dumps(result))); db.commit()
    return result

def selected(db,wid,sid):
    row=db.get(DispatchPlan,wid)
    if not row: return None
    step=db.get(WorkflowStep,sid); run=db.get(WorkflowRun,wid)
    item=json.loads(row.body)[step.role_code]
    p=db.get(AIProfile,item['profile_id'])
    eligible(db,p,run.project_id)
    if profile_hash(p)!=item['hash']: raise ValueError('Pinned profile changed')
    return p

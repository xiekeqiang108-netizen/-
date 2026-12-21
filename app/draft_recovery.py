"""Offline recovery of committed draft checkpoints, never replay uncertain calls."""
import argparse
import json
from sqlalchemy import select, update
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .autoflow import AutoFlow, profile_hash, next_step
from .baseline import BaselineRun, verify
from .collaboration import Handoff, StructuredRun, fingerprint, SCHEMAS, GATES
from .dispatch import selected, eligible
from .models import AIProfile, AuditLog
from .v20_models import WorkflowRun, WorkflowStep, ExecutionProposal, TestRun, AgentRole
from .efficiency import StepMetric
from .quality import digest

from .draft_models import DraftCheckpoint

def preview(db, wid):
    from .orchestration import Pipeline
    from .validation_flow import ValidationRun
    from .repair_flow import RepairFlow
    from .coordinator import QueueEntry
    from .scheduler import Schedule
    a, run, cp = db.get(AutoFlow,wid), db.get(WorkflowRun,wid), db.get(DraftCheckpoint,wid)
    if not a or not run or not cp or a.state != 'running':
        raise ValueError('Interrupted checkpoint required; uncertain claims cannot be replayed')
    if not db.get(BaselineRun,wid) or not db.get(StructuredRun,wid):
        raise ValueError('Structured baseline required')
    verify(db,wid)
    if any(db.get(m,wid) for m in (ValidationRun,RepairFlow,QueueEntry,Schedule)) or db.scalar(select(ExecutionProposal.id).where(ExecutionProposal.workflow_id==wid).limit(1)) or db.scalar(select(TestRun.id).where(TestRun.workflow_id==wid).limit(1)):
        raise ValueError('Downstream or competing activity requires manual inspection')
    pipe=db.get(Pipeline,wid)
    if pipe and (pipe.state!='waiting_drafts' or pipe.project_id!=run.project_id):
        raise ValueError('Pipeline not safe for draft recovery')
    base=db.get(AIProfile,a.profile_id)
    eligible(db,base,run.project_id)
    if profile_hash(base)!=a.profile_hash: raise ValueError('Base model changed')
    rows=list(db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id==wid).order_by(WorkflowStep.id)))
    if [s.role_code for s in rows]!=list(SCHEMAS): raise ValueError('Unexpected role sequence')
    parents=[]; records=[]; pending=False; last=None
    for s in rows:
        h=db.get(Handoff,s.id)
        if s.status=='pending':
            pending=True
            if h or s.output_text or s.completed_at or db.scalar(select(StepMetric.id).where(StepMetric.step_id==s.id).limit(1)):
                raise ValueError('Pending step has execution evidence')
        elif s.status=='completed' and not pending:
            if not h or h.body!=s.output_text or fingerprint(h.body)!=h.fingerprint or not s.completed_at:
                raise ValueError('Invalid committed handoff')
            body=json.loads(h.body)
            if body.get('role')!=s.role_code or body.get('schema_version')!=1 or body.get('parents')!=parents:
                raise ValueError('Broken handoff chain')
            SCHEMAS[s.role_code].model_validate(body['artifact'])
            if h.state not in ('approved','pending') or (h.state=='pending' and s.role_code not in GATES): raise ValueError('Unusable approval')
            if records and records[-1][3] != 'approved': raise ValueError('Unapproved predecessor')
            parents.append({'step_id':s.id,'fingerprint':h.fingerprint}); last=s
        else: raise ValueError('Uncertain or failed step requires manual inspection')
        p=selected(db,wid,s.id) or base
        role=db.scalar(select(AgentRole).where(AgentRole.code==s.role_code))
        if not role or not role.enabled or (role.profile_id and role.profile_id!=p.id): raise ValueError('Role configuration unavailable')
        records.append([s.id,s.role_code,s.status,h.state if h else None,h.fingerprint if h else None,p.id,profile_hash(p),digest([role.system_prompt,s.instructions])])
    if not last or last.id!=cp.step_id: raise ValueError('Checkpoint has no committed result; do not replay')
    p=selected(db,wid,last.id) or base
    if p.id!=cp.profile_id or profile_hash(p)!=cp.profile_hash: raise ValueError('Checkpoint model changed')
    metric=db.scalar(select(StepMetric).where(StepMetric.step_id==last.id).order_by(StepMetric.id.desc()).limit(1))
    if not metric or metric.outcome!='completed' or metric.profile_id!=p.id: raise ValueError('Missing committed execution record')
    state,_=next_step(db,wid)
    if state not in ('ready','waiting_approval','drafts_complete'): raise ValueError('Unsafe continuation')
    return {'workflow_id':wid,'project_id':run.project_id,'checkpoint_step_id':last.id,'next_state':state,'fingerprint':digest([wid,run.project_id,a.profile_hash,db.get(BaselineRun,wid).fingerprint,records,metric.id,pipe.state if pipe else None])}


def recover(db,wid,expected):
    result=preview(db,wid)
    if result['fingerprint']!=expected: raise ValueError('Recovery approval changed')
    if db.execute(update(AutoFlow).where(AutoFlow.workflow_id==wid,AutoFlow.state=='running').values(state=result['next_state'])).rowcount!=1:
        raise ValueError('Claim changed')
    if result['next_state']=='drafts_complete': db.get(WorkflowRun,wid).status='review_pending'
    db.add(AuditLog(action='v98.draft_recovery',target=str(wid),detail=result['fingerprint']+' '+result['next_state']))
    db.commit()
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('workflow_id',type=int)
    p.add_argument('--approve-fingerprint')
    p.add_argument('--confirm-all-services-stopped',action='store_true',required=True)
    args=p.parse_args()
    from .runtime_lock import exclusive
    from .db import SessionLocal
    with exclusive():
        from . import main as api
        with SessionLocal() as db:
            result=recover(db,args.workflow_id,args.approve_fingerprint) if args.approve_fingerprint else preview(db,args.workflow_id)
            print(json.dumps(result,indent=2))



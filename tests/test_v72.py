import asyncio
from app import main as api
from app.db import SessionLocal
from app.models import AIProfile
from app.v20_models import WorkflowRun, ExecutionProposal
from app.orchestration import Pipeline
from app.validation_flow import ValidationRun
from app.repair_flow import tick
from test_v20 import client, project_and_profile

def test_stale_repair_authorization(monkeypatch):
    p,a=project_and_profile(); _,b=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        db.get(AIProfile,b).model='reviewer-v72'
        w=WorkflowRun(project_id=pid,title='repair fixture',input_text='fixture'); db.add(w); db.flush()
        prop=ExecutionProposal(project_id=pid,workflow_id=w.id,title='failed',patch_text='fixture'); db.add(prop); db.flush()
        db.add_all([Pipeline(workflow_id=w.id,project_id=pid,state='test_failed'),ValidationRun(workflow_id=w.id,project_id=pid,proposal_id=prop.id,state='test_failed')]); wid=w.id; db.commit()
    url=f'/api/v72/projects/{pid}/workflows/{wid}/repair-flow'
    assert client.post(url,json=dict(author_id=a,reviewer_id=b)).status_code==403
    assert client.post(url,json=dict(author_id=a,reviewer_id=a,approved=True)).status_code==409
    assert client.post(url,json=dict(author_id=a,reviewer_id=b,approved=True)).status_code==200
    assert client.post(url,json=dict(author_id=a,reviewer_id=b,approved=True)).status_code==409
    with SessionLocal() as db:
        db.get(AIProfile,a).model='changed'; db.commit()
    async def forbidden(*args): raise AssertionError('must not call repair')
    monkeypatch.setattr(api,'repair_loop',forbidden)
    assert asyncio.run(tick())
    assert client.get(url).json()['state']=='error'
    assert not asyncio.run(tick())

def test_repair_flow_success_dispatch(monkeypatch):
    from app.v23_models import RepairAttempt
    from app import repair_flow as rf
    p,a=project_and_profile(); _,b=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        db.get(AIProfile,b).model='reviewer-success-v72'
        w=WorkflowRun(project_id=pid,title='success fixture',input_text='fixture'); db.add(w); db.flush()
        prop=ExecutionProposal(project_id=pid,workflow_id=w.id,title='failed',patch_text='fixture'); db.add(prop); db.flush()
        db.add_all([Pipeline(workflow_id=w.id,project_id=pid,state='test_failed'),ValidationRun(workflow_id=w.id,project_id=pid,proposal_id=prop.id,state='test_failed')]); wid=w.id; root=prop.id; db.commit()
    url=f'/api/v72/projects/{pid}/workflows/{wid}/repair-flow'
    assert client.post(url,json=dict(author_id=a,reviewer_id=b,approved=True,max_attempts=2)).status_code==200
    calls=[]
    async def repair(pid_arg,root_arg,payload,db):
        assert (pid_arg,root_arg,payload.profile_id,payload.max_attempts)==(pid,root,a,2)
        child=ExecutionProposal(project_id=pid,workflow_id=wid,title='fixed',patch_text='fixed'); db.add(child); db.flush()
        db.add(RepairAttempt(root_id=root,parent_id=root,child_id=child.id,number=1,status='passed')); db.commit(); calls.append(child.id)
    async def review(pid_arg,child,payload,db):
        assert (pid_arg,child,payload.profile_id,payload.fingerprint)==(pid,calls[0],b,'fixture-token')
        return {'approved':True}
    monkeypatch.setattr(api,'repair_loop',repair)
    monkeypatch.setattr(rf,'review',review)
    monkeypatch.setattr(rf,'token',lambda db,p:'fixture-token')
    assert asyncio.run(tick())
    assert client.get(url).json()==dict(state='awaiting_human_review',child_id=calls[0],human_approval_required=True)
    assert not asyncio.run(tick())

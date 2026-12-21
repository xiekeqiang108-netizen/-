import asyncio,json
import pytest
from app import main
from app.autoflow import AutoFlow,tick
from app.draft_recovery import DraftCheckpoint,preview,recover
from app.db import SessionLocal
from app.interview import QUESTIONS
from app.collaboration import Handoff
from app.v20_models import WorkflowStep
from sqlalchemy import select
from test_v20 import client,project_and_profile


def test_committed_draft_recovery(monkeypatch):
    p,profile=project_and_profile(); pid=p['id']; url=f'/api/v33/projects/{pid}/interviews'
    def post(path,body):
        r=client.post(path,json=body); assert r.status_code==200,r.text; return r.json()
    req=post(url,{'brief':'Recovery fixture','answers':{k:'confirmed' for k in QUESTIONS}})
    post(f"{url}/{req['id']}/decision",{'fingerprint':req['fingerprint'],'approved':True})
    wid=post(f'/api/v40/projects/{pid}/workflows',{'interview_id':req['id'],'fingerprint':req['fingerprint'],'title':'Recovery fixture'})['workflow_id']
    post(f'/api/v41/workflows/{wid}/authorize',{'profile_id':profile,'approved':True})
    calls=[]
    async def mock(*args):
        calls.append(1)
        return json.dumps(dict(summary='fixture',risks=[],**(dict(requirements=['x'],questions=[]) if len(calls)==1 else dict(modules=['x'],interfaces=[]))))
    monkeypatch.setattr(main,'_call_ai',mock)
    assert asyncio.run(tick())
    with SessionLocal() as db:
        a=db.get(AutoFlow,wid); a.state='running'; db.commit()
        result=preview(db,wid); assert result['next_state']=='waiting_approval'
        cp=db.get(DraftCheckpoint,wid)
        original=cp.step_id
        cp.step_id=db.scalar(select(WorkflowStep.id).where(WorkflowStep.workflow_id==wid,WorkflowStep.status=='pending').order_by(WorkflowStep.id)); db.commit()
        with pytest.raises(ValueError): preview(db,wid)
        cp.step_id=original; db.commit()
        with pytest.raises(ValueError): recover(db,wid,'wrong')
        assert recover(db,wid,result['fingerprint'])['next_state']=='waiting_approval'
        with pytest.raises(ValueError): recover(db,wid,result['fingerprint'])
        h=db.get(Handoff,original); fp=h.fingerprint
    assert not asyncio.run(tick()); assert len(calls)==1
    post(f'/api/v32/workflows/{wid}/handoffs/{original}/decision',{'fingerprint':fp,'approved':True})
    assert asyncio.run(tick()); assert len(calls)==2
    with SessionLocal() as db:
        db.get(AutoFlow,wid).state='cancelled'; db.commit()

import asyncio,json
from app import main,evaluation
from app.db import SessionLocal
from app.models import AIProfile
from app.autoflow import tick
from app.interview import QUESTIONS
from test_v20 import client,project_and_profile

def test_dispatch(monkeypatch):
    project,a=project_and_profile(); _,b=project_and_profile(); pid=project['id']
    monkeypatch.delenv('UDF_TEST_KEY',raising=False)
    with SessionLocal() as db:
        db.get(AIProfile,b).model='coder-v63'; db.commit()
    for profile,tasks in [(a,['requirements','architecture','review']),(b,['coding'])]:
        assert client.put(f'/api/v36/capabilities/{profile}',json=dict(tasks=tasks,rating=5,input_usd_per_million=0,output_usd_per_million=0)).status_code==200
        answers=iter(['{"count":3}','[2,4,6]','3'])
        async def fake(*args,**kwargs): return next(answers)
        monkeypatch.setattr(evaluation,'complete',fake)
        assert client.post(f'/api/v45/evaluate/{profile}').json()['passed']==3
    def post(path,body):
        r=client.post(path,json=body); assert r.status_code==200,r.text; return r.json()
    url=f'/api/v33/projects/{pid}/interviews'
    req=post(url,{'brief':'Dispatch fixture','answers':{k:'confirmed' for k in QUESTIONS}})
    post(f"{url}/{req['id']}/decision",{'fingerprint':req['fingerprint'],'approved':True})
    wid=post(f'/api/v40/projects/{pid}/workflows',{'interview_id':req['id'],'fingerprint':req['fingerprint'],'title':'Dispatch fixture'})['workflow_id']
    path=f'/api/v63/workflows/{wid}'
    plan=post(path+'/preview',{})
    assert plan['analyst']['profile_id']==a and plan['developer']['profile_id']==b
    assert client.post(path+'/authorize',json={'expected':plan}).status_code==403
    assert client.post(path+'/authorize',json={'expected':{},'approved':True}).status_code==409
    post(path+'/authorize',{'expected':plan,'approved':True})
    calls=[]
    drafts=[dict(requirements=['x'],questions=[]),dict(modules=['x'],interfaces=[]),dict(tasks=['x'],acceptance=['x']),dict(patch='fixture patch'),dict(test_plan=['x']),dict(blockers=[],recommendations=[])]
    async def mock(profile,*args):
        d=drafts[len(calls)]; calls.append(profile.id); return json.dumps(dict(summary='fixture',risks=[],**d))
    monkeypatch.setattr(main,'_call_ai',mock)
    for i in range(6):
        assert asyncio.run(tick()); h=client.get(f'/api/v32/workflows/{wid}/handoffs').json()[-1]
        if h['state']=='pending': post(f"/api/v32/workflows/{wid}/handoffs/{h['step_id']}/decision",{'fingerprint':h['fingerprint'],'approved':True})
    assert calls==[a,a,a,b,b,a]
    from app.dispatch import selected
    from app.v20_models import WorkflowStep
    from sqlalchemy import select
    import pytest
    with SessionLocal() as db:
        sid=db.scalar(select(WorkflowStep.id).where(WorkflowStep.workflow_id==wid,WorkflowStep.role_code=='developer'))
        db.get(AIProfile,b).model='changed'; db.commit()
        with pytest.raises(ValueError): selected(db,wid,sid)

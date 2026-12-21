import asyncio,json
from app import main
from app.autoflow import tick
from app.interview import QUESTIONS
from test_v20 import client,project_and_profile

def test_autoflow(monkeypatch):
    p,profile=project_and_profile(); pid=p['id']; url=f'/api/v33/projects/{pid}/interviews'
    def post(path,body):
        r=client.post(path,json=body); assert r.status_code==200,r.text; return r.json()
    req=post(url,{'brief':'Auto flow fixture','answers':{k:'confirmed' for k in QUESTIONS}})
    post(f"{url}/{req['id']}/decision",{'fingerprint':req['fingerprint'],'approved':True})
    wid=post(f'/api/v40/projects/{pid}/workflows',{'interview_id':req['id'],'fingerprint':req['fingerprint'],'title':'Auto flow'})['workflow_id']
    path=f'/api/v41/workflows/{wid}/authorize'
    assert client.post(path,json={'profile_id':profile}).status_code==403
    post(path,{'profile_id':profile,'approved':True})
    calls=[]
    drafts=[dict(requirements=['x'],questions=[]),dict(modules=['x'],interfaces=[]),dict(tasks=['x'],acceptance=['x']),dict(patch='fixture patch'),dict(test_plan=['x']),dict(blockers=[],recommendations=[])]
    async def mock(*args):
        d=drafts[len(calls)]; calls.append(1); return json.dumps(dict(summary='fixture',risks=[],**d))
    monkeypatch.setattr(main,'_call_ai',mock)
    steps=next(x['steps'] for x in client.get(f'/api/projects/{pid}/v2/workflows').json() if x['workflow']['id']==wid)
    assert client.post(f"/api/v2/workflows/{wid}/steps/{steps[0]['id']}/run",json={'profile_id':profile}).status_code==409
    for i in range(6):
        assert asyncio.run(tick()); assert len(calls)==i+1
        h=client.get(f'/api/v32/workflows/{wid}/handoffs').json()[-1]
        if h['state']=='pending':
            assert not asyncio.run(tick()); assert len(calls)==i+1
            post(f"/api/v32/workflows/{wid}/handoffs/{h['step_id']}/decision",{'fingerprint':h['fingerprint'],'approved':True})
    assert not asyncio.run(tick())
    assert next(x['state'] for x in client.get('/api/v41/workflows').json() if x['workflow_id']==wid)=='drafts_complete'

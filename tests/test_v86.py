import json
from app import experiment
from app.db import SessionLocal
from app.models import AIProfile
from test_v20 import client, project_and_profile

def setup():
    project,profile=project_and_profile(); pid=project['id']; base=f'/api/v64/projects/{pid}/strategies'
    a=client.post(base,json={'role':'developer','body':'baseline guidance'}).json()
    b=client.post(base,json={'role':'developer','body':'candidate guidance'}).json()
    assert client.post(f'{base}/{a["id"]}/approve',json={'approved':True,'fingerprint':a['fingerprint']}).status_code==200
    assert client.post(f'{base}/roles/developer/activate',json={'strategy_id':a['id'],'approved':True}).status_code==200
    req=dict(role='developer',profile_id=profile,baseline_id=a['id'],candidate_id=b['id'],baseline_fingerprint=a['fingerprint'],candidate_fingerprint=b['fingerprint'],approved=True)
    return pid,profile,base,req

def test_paired_experiment(monkeypatch):
    pid,profile,base,req=setup(); url=f'/api/v86/projects/{pid}/experiments'; calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(messages); i=(len(calls)-1)//2
        return json.dumps(experiment.CASES[i][2]) if 'candidate guidance' in messages[-1]['content'] else 'null'
    monkeypatch.setattr(experiment,'complete',fake)
    assert client.post(url,json=dict(req,approved=False)).status_code==403
    assert client.post(url,json=dict(req,candidate_fingerprint='wrong')).status_code==409
    assert not calls
    r=client.post(url,json=req); assert r.status_code==200,r.text
    result=r.json(); assert result['complete'] and result['scores']=={'baseline':0,'candidate':6}
    assert result['recommendation']=='review_candidate' and len(calls)==12
    state=client.get(base).json(); assert state['active']['developer']==req['baseline_id']
    assert not next(s for s in state['versions'] if s['id']==req['candidate_id'])['approved']
    other,_=project_and_profile(); assert client.get(f'/api/v86/projects/{other["id"]}/experiments').json()==[]
    assert client.post(f'/api/v86/projects/{other["id"]}/experiments',json=req).status_code==404
    assert len(client.get(url).json())==1

def test_experiment_stops_on_model_change(monkeypatch):
    pid,profile,base,req=setup(); calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(1)
        with SessionLocal() as db:
            db.get(AIProfile,profile).model='changed'; db.commit()
        return '[1,68]'
    monkeypatch.setattr(experiment,'complete',fake)
    r=client.post(f'/api/v86/projects/{pid}/experiments',json=req).json()
    assert not r['complete'] and len(calls)==1 and r['recommendation']=='no_change'

import json
from app import benchmark
from app.db import SessionLocal
from app.models import AIProfile
from test_v20 import client, project_and_profile

def test_benchmark(monkeypatch):
    project,pid=project_and_profile(); other,_=project_and_profile()
    url=f'/api/v82/projects/{project["id"]}/benchmark/{pid}'
    answers=iter([json.dumps(c[2]) for c in benchmark.CASES])
    calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(kwargs); return next(answers)
    monkeypatch.setattr(benchmark,'complete',fake)
    assert client.post(url,json={'approved':False}).status_code==403
    assert not calls
    r=client.post(url,json={'approved':True}); assert r.status_code==200,r.text
    assert r.json()['passed']==6 and r.json()['complete']
    assert all(c['project_id']==project['id'] for c in calls)
    assert client.get(url).json()[0]['current']
    assert client.get(f'/api/v82/projects/{other["id"]}/benchmark/{pid}').json()==[]
    with SessionLocal() as db:
        p=db.get(AIProfile,pid); p.base_url='https://example.com/v1'; db.commit()
    assert not client.get(url).json()[0]['current']
    assert client.post(url,json={'approved':True}).status_code==403
    assert len(calls)==6

def test_benchmark_error(monkeypatch):
    project,pid=project_and_profile()
    async def fail(*a,**k): raise RuntimeError('private error')
    monkeypatch.setattr(benchmark,'complete',fail)
    r=client.post(f'/api/v82/projects/{project["id"]}/benchmark/{pid}',json={'approved':True}).json()
    assert not r['complete'] and r['passed']==0 and len(r['results'])==1
    assert 'private error' not in str(r)

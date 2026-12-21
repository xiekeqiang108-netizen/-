import json
from app import main
from test_v20 import project_and_profile, client

def test_structured_handoff(monkeypatch):
    project,pid=project_and_profile()
    w=client.post(f"/api/projects/{project['id']}/v2/workflows",json={'title':'Structured','input_text':'Build an order system'}).json()
    wid=w['workflow']['id']; a,b=[x['id'] for x in w['steps'][:2]]
    assert client.post(f'/api/v32/workflows/{wid}/enable').status_code==200
    assert client.post('/api/v30/queue',json={'workflow_id':wid}).status_code==409
    async def bad(*args): return 'not JSON'
    monkeypatch.setattr(main,'_call_ai',bad)
    def run(s): return client.post(f'/api/v2/workflows/{wid}/steps/{s}/run',json={'profile_id':pid})
    assert run(a).status_code==502
    async def good(*args): return json.dumps({'summary':'Order system','risks':[],'requirements':['create order'],'questions':[]})
    monkeypatch.setattr(main,'_call_ai',good)
    assert run(a).status_code==200
    assert run(b).status_code==409
    h=client.get(f'/api/v32/workflows/{wid}/handoffs').json()[0]
    path=f'/api/v32/workflows/{wid}/handoffs/{a}/decision'
    assert client.post(path,json={'fingerprint':'bad','approved':True}).status_code==409
    assert client.post(path,json={'fingerprint':h['fingerprint'],'approved':True}).status_code==200
    async def architect(*args):
        assert h['fingerprint'] in args[2]
        return json.dumps({'summary':'Architecture','risks':[],'modules':['orders'],'interfaces':['POST /orders']})
    monkeypatch.setattr(main,'_call_ai',architect)
    assert run(b).status_code==200
    assert client.get(f'/api/v32/workflows/{wid}/handoffs').json()[1]['body']['parents'][0]['fingerprint']==h['fingerprint']

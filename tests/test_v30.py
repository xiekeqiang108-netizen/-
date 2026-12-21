from local_http import TestClient
from app.main import app
from uuid import uuid4

def test_queue():
    c=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="}); slug='q'+uuid4().hex[:10]
    p=c.post('/api/projects',json={'name':slug,'slug':slug}).json()
    w=c.post(f"/api/projects/{p['id']}/v2/workflows",json={'title':'Queue test','input_text':'Test coordination requirements'}).json()['workflow']['id']
    assert c.post('/api/v30/queue',json={'workflow_id':w,'priority':90}).status_code==200
    assert c.post('/api/v30/queue',json={'workflow_id':w}).status_code==409
    assert c.post(f'/api/v30/queue/{w}/pause').json()['state']=='paused'
    assert c.post(f'/api/v30/queue/{w}/resume').json()['state']=='queued'
    assert c.post(f'/api/v30/queue/{w}/cancel').json()['state']=='cancelled'
    assert c.post(f'/api/v30/queue/{w}/resume').status_code==409
    assert any(x['workflow_id']==w and x['total']==6 for x in c.get('/api/v30/queue').json())

from app.main import app
from app.db import SessionLocal
from app.models import AIProfile
from local_http import TestClient


def test_routing(monkeypatch):
    with SessionLocal() as db:
        a=AIProfile(name='v36local',base_url='http://127.0.0.1:11434/v1',model='local')
        b=AIProfile(name='v36cloud',base_url='https://example.com/v1',model='remote')
        db.add_all([a,b]); db.commit(); ids=[a.id,b.id]
    client=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})
    for pid,rating in zip(ids,[3,5]):
        assert client.put(f'/api/v36/capabilities/{pid}',json=dict(tasks=['coding'],rating=rating,input_usd_per_million='1',output_usd_per_million='2')).status_code==200
    req=dict(task='coding',input_tokens=1000,output_tokens=100,allow_cloud=True,max_estimated_usd='0.01')
    monkeypatch.setenv('UDF_ALLOW_CLOUD','0')
    assert len(client.post('/api/v36/recommend',json=req).json()['candidates'])==1
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1')
    assert client.post('/api/v36/recommend',json=req).json()['recommended']['profile_id']==ids[0]
    req['minimum_rating']=4
    assert client.post('/api/v36/recommend',json=req).json()['recommended']['profile_id']==ids[1]
    req['max_estimated_usd']='0'
    assert client.post('/api/v36/recommend',json=req).json()['recommended'] is None
    with SessionLocal() as db:
        db.get(AIProfile,ids[1]).model='changed'; db.commit()
    req['max_estimated_usd']='1'
    assert client.post('/api/v36/recommend',json=req).json()['recommended'] is None
    assert client.get('/api/v36/usage-summary').status_code==200

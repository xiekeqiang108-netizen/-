import asyncio
import pytest
from types import SimpleNamespace
from app import evaluation
from app.model_gateway import complete
from app.db import SessionLocal
from app.models import AIProfile
from test_v20 import client, project_and_profile

def test_evaluation(monkeypatch):
    _,pid=project_and_profile()
    answers=iter(['{"count":3}', '[2,4,6]', 'true'])
    async def fake(*args,**kwargs): return next(answers)
    monkeypatch.setattr(evaluation,'complete',fake)
    url=f'/api/v45/evaluate/{pid}'
    r=client.post(url); assert r.status_code==200; assert r.json()['passed']==2
    assert client.get(f'/api/v45/evaluations/{pid}').json()[0]['current']
    with SessionLocal() as db:
        p=db.get(AIProfile,pid); p.model='changed'; p.base_url='https://example.com/v1'; db.commit()
    assert not client.get(f'/api/v45/evaluations/{pid}').json()[0]['current']
    assert client.post(url).status_code==403

def test_monthly_limit(monkeypatch):
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1'); monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','999'); monkeypatch.setenv('UDF_MONTHLY_CLOUD_CALLS','0')
    p=SimpleNamespace(id=1,base_url='https://example.com/v1',model='test',api_key_env='TEST_KEY')
    with pytest.raises(ValueError,match='Monthly cloud call limit'): asyncio.run(complete(p,[]))

def test_evaluation_failure(monkeypatch):
    _,pid=project_and_profile()
    async def fail(*args,**kwargs): raise RuntimeError('private error')
    monkeypatch.setattr(evaluation,'complete',fail)
    r=client.post(f'/api/v45/evaluate/{pid}').json()
    assert r['passed']==0 and len(r['results'])==1 and r['results'][0]['status']=='error'

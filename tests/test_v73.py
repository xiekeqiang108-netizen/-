import json
from sqlalchemy import select, func
from app.db import SessionLocal
from app.models import AIProfile
from app.budget import BudgetReservation
from test_v20 import client, project_and_profile

def test_project_preview(monkeypatch):
    project, local = project_and_profile()
    pid = project['id']
    with SessionLocal() as db:
        p = AIProfile(name='v73-cloud',base_url='https://example.com/v1',model='v73',api_key_env='')
        db.add(p); db.commit(); remote=p.id
        before=db.scalar(select(func.count(BudgetReservation.id)))
    for i,r in [(local,3),(remote,5)]:
        assert client.put(f'/api/v36/capabilities/{i}',json=dict(tasks=['coding'],rating=r,input_usd_per_million='1',output_usd_per_million='2')).status_code==200
    req=dict(task='coding',minimum_rating=5,input_tokens=100,output_tokens=100,allow_cloud=True,max_estimated_usd='1')
    url=f'/api/v73/projects/{pid}/preview'
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1')
    monkeypatch.setenv('UDF_CLOUD_ENDPOINTS','["https://example.com/v1"]')
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS','{}')
    assert remote not in [x['profile_id'] for x in client.post(url,json=req).json()['candidates']]
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS',json.dumps({str(pid):[dict(profile_id=remote,endpoint='https://example.com/v1',model='v73',credential='',cloud=True)]}))
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps(dict(prices={str(remote):dict(endpoint='https://example.com/v1',model='v73',input=1,output=2)},daily=1,monthly=1,projects={str(pid):1})))
    assert remote in [x['profile_id'] for x in client.post(url,json=req).json()['candidates']]
    req['minimum_rating']=3
    assert client.post(url,json=req).json()['recommended']['local']
    req['allow_cloud']=False
    assert all(x['local'] for x in client.post(url,json=req).json()['candidates'])
    with SessionLocal() as db:
        assert db.scalar(select(func.count(BudgetReservation.id)))==before

    req['allow_cloud']=True
    req['minimum_rating']=5
    req['max_estimated_usd']='0.0003'  # routing estimate passes, conservative actual-price estimate does not
    result=client.post(url,json=req).json()
    assert remote not in [x['profile_id'] for x in result['candidates']]
    req['max_estimated_usd']='1'
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','0')
    assert remote not in [x['profile_id'] for x in client.post(url,json=req).json()['candidates']]
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','20')
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps(dict(prices={str(remote):dict(endpoint='https://example.com/v1',model='v73',input=1,output=2)},daily=0,monthly=1,projects={str(pid):1})))
    assert remote not in [x['profile_id'] for x in client.post(url,json=req).json()['candidates']]
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps(dict(prices={str(remote):dict(endpoint='https://example.com/v1',model='v73',input=1,output=2)},daily=1,monthly=1,projects={str(pid):1})))
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS','{}')
    assert remote not in [x['profile_id'] for x in client.post(url,json=req).json()['candidates']]
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','invalid')
    assert client.post(url,json=req).status_code==503
    with SessionLocal() as db:
        assert db.scalar(select(func.count(BudgetReservation.id)))==before

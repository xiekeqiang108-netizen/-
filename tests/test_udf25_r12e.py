"""API and database; source outcomes and model responses use test doubles."""
import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25 import review_knowledge as rk
from test_udf25_r12d import pair,preview,approve,run as business_run
from test_udf25_r11e import enabled,isolated_test_history
from test_udf25_r11d import fixture,repair
from test_udf25_r12b import stub
from test_udf25_r06c import run
from test_v20 import client

@pytest.fixture(autouse=True)
def model(monkeypatch):
    monkeypatch.setenv('UDF_R06C_ENABLE','1');monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')


def setup(monkeypatch,regression=False):
    pid,i,url,v,_,_=pair(monkeypatch,'2\n' if regression else '1\n','4\n' if regression else '2\n')
    p=preview(url).json();assert approve(url,p).status_code==200
    _,_,_,_,_,routes=fixture();route=routes['main.py'];parent=repair(route,'main.py','print(2)\n');target=int(route.split('/')[4])
    path=url+'/review-knowledge';body=dict(experience_id=p['id'],target_project_id=target)
    return path,body,route,parent,url,p,pid,i,v


def share(path,body):
    x=client.post(path+'/preview',json=body);assert x.status_code==200,x.text
    p=x.json();q=client.post(path+'/approve',json={**body,'fingerprint':p['fingerprint'],'confirmed':True});assert q.status_code==200,q.text
    return q.json()


def model_preview(route,parent,ids):return client.post(route+'/repair-model/preview',json=dict(parent_revision=parent,paths=['main.py'],review_knowledge_ids=ids))
def revoke(path,p):return client.post(path+'/'+p['id']+'/revoke',json=dict(fingerprint=p['fingerprint'],confirmed=True))


def test_target_scoped_and_receipt(enabled,monkeypatch):
    path,b,route,parent,url,e,*_=setup(monkeypatch);p=share(path,b)
    target='/api/v91/projects/'+str(b['target_project_id'])+'/review-knowledge'
    a=client.get(target).json()['advice'];assert len(a)==1 and a[0]['valid'] and a[0]['category']=='independent_retest'
    assert TestClient(app).get(target).status_code==401
    q=model_preview(route,parent,[p['id']]);assert q.status_code==200,q.text
    q=q.json();msg=json.loads(q['messages'][1]['content']);assert msg['reviewed_general_advice']==[dict(category=a[0]['category'],advice=a[0]['advice'])]
    assert e['id'] not in json.dumps(q['messages']) and p['id'] not in json.dumps(q['messages'])
    assert 'expected_output' not in json.dumps(q['messages'])
    stub(monkeypatch);r=run(route+'/repair-model',q);assert r.status_code==200,r.text
    out=r.json();assert out['receipt']['knowledge_refs']==[p['id']] and out['receipt']['state']=='success'
    d=out['draft'];x=client.post(route+'/repair-iteration/preview',json=d);assert x.status_code==200,x.text
    assert client.post(route+'/repair-iteration/save',json={**d,'approval':x.json()['approval'],'confirmed':True}).status_code==200


def test_cross_project_and_duplicate(enabled,monkeypatch):
    path,b,route,parent,url,e,*_=setup(monkeypatch);p=share(path,b)
    _,_,_,_,_,routes=fixture();r=routes['main.py'];other=repair(r,'main.py','print(2)\n')
    assert model_preview(r,other,[p['id']]).status_code==409
    assert model_preview(route,parent,[p['id'],p['id']]).status_code==409
    assert client.post(path+'/preview',json=b).status_code==409
    assert client.post(path+'/preview',json={**b,'target_project_id':999999999}).status_code==404


def test_revoke_before_call_and_save(enabled,monkeypatch):
    path,b,route,parent,*_=setup(monkeypatch);p=share(path,b);q=model_preview(route,parent,[p['id']]).json();assert revoke(path,p).status_code==200
    assert run(route+'/repair-model',q).status_code==409
    path,b,route,parent,*_=setup(monkeypatch);p=share(path,b);q=model_preview(route,parent,[p['id']]).json();stub(monkeypatch)
    d=run(route+'/repair-model',q).json()['draft'];x=client.post(route+'/repair-iteration/preview',json=d);assert x.status_code==200,x.text
    assert revoke(path,p).status_code==200
    assert client.post(route+'/repair-iteration/save',json={**d,'approval':x.json()['approval'],'confirmed':True}).status_code==409


def test_source_withdrawal(enabled,monkeypatch):
    path,b,route,parent,url,e,*_=setup(monkeypatch);p=share(path,b)
    assert client.post(url+'/review-experiences/'+e['id']+'/withdraw',json={'fingerprint':e['fingerprint'],'confirmed':True}).status_code==200
    assert not client.get(path).json()['shares'][0]['valid']
    assert model_preview(route,parent,[p['id']]).status_code==409


def test_regression_and_changed_evidence(enabled,monkeypatch):
    path,b,route,parent,url,e,pid,i,v=setup(monkeypatch,True);p=share(path,b);assert p['share']['category']=='regression_guard'
    business_run(pid,i,url,v,monkeypatch,'4\n')
    assert not client.get(path).json()['shares'][0]['valid']
    assert model_preview(route,parent,[p['id']]).status_code==409


def test_concurrent_approval(enabled,monkeypatch):
    path,b,*_=setup(monkeypatch);p=client.post(path+'/preview',json=b).json()
    def save(_):return client.post(path+'/approve',json={**b,'fingerprint':p['fingerprint'],'confirmed':True}).status_code
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(save,range(2)))==[200,409]


def test_tampering_detected(enabled,monkeypatch):
    path,b,*_=setup(monkeypatch);p=share(path,b)
    with SessionLocal() as db:r=db.get(rk.Share,p['id']);original=r.payload;r.payload='{}';db.commit()
    assert client.get(path).status_code==409
    with SessionLocal() as db:r=db.get(rk.Share,p['id']);r.payload=original;db.commit()


def test_revocation_while_model_running(enabled,monkeypatch):
    from app.udf25 import local_repair_model as lm
    from test_udf25_r06c import envelope
    path,b,route,parent,*_=setup(monkeypatch);p=share(path,b);q=model_preview(route,parent,[p['id']]).json()
    async def respond(cfg,msg):
        assert revoke(path,p).status_code==200
        info=json.loads(msg[1]['content']);f=info['context']['files'][0]
        return envelope(dict(paths=['main.py'],context_fingerprint=info['context_fingerprint'],diagnosis='unverified',edits=[dict(path='main.py',before_sha256=f['before_sha256'],content='print(4)\n')]))
    monkeypatch.setattr(lm,'request_model',respond)
    data=run(route+'/repair-model',q).json();assert data['receipt']['state']=='stale' and data['draft'] is None

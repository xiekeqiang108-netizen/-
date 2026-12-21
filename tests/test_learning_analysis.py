import json
import pytest
from app import learning_analysis as la
from app.db import SessionLocal
from app.models import AIProfile
from app.v20_models import TestRun as RecordedTest
from app.knowledge import Knowledge
from test_v20 import client, project_and_profile


def setup_failure():
    p,profile=project_and_profile(); pid=p['id']
    t=client.post(f'/api/projects/{pid}/v2/test-runs',json={'test_name':'manual','status':'failed','exit_code':1,'output':'AssertionError\nModuleNotFoundError: private.module\npassword=super-secret-123'}).json()
    url=f'/api/learning-analysis/projects/{pid}'
    path=f'{url}/failures/{t["id"]}'
    req={'profile_id':profile,'approved':True,'fingerprint':client.get(path+'/preview').json()['fingerprint']}
    return pid,profile,t['id'],url,path,req


def test_failure_analysis_and_draft(monkeypatch):
    pid,profile,tid,url,path,req=setup_failure(); other,_=project_and_profile(); calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(messages)
        assert 'private.module' not in str(messages) and 'super-secret' not in str(messages)
        assert kwargs['project_id']==pid
        return json.dumps({'hypotheses':[{'category':'dependency','evidence':['import'],'explanation':'Possible import failure','verification':'Check installed dependencies in isolation'}]})
    monkeypatch.setattr(la,'complete',fake)
    assert client.post(path+'/analyze',json=req|{'approved':False}).status_code==403
    assert client.get(path.replace(f'/projects/{pid}/',f'/projects/{other["id"]}/')+'/preview').status_code==404
    assert not calls
    r=client.post(path+'/analyze',json=req); assert r.status_code==200,r.text
    rid=r.json()['id']; assert r.json()['result']['root_cause']=='unconfirmed'
    assert len(client.get(url+'/reports').json())==1
    assert client.get(url+'/reports').json()[0]['current']
    assert client.get(url.replace(f'/projects/{pid}',f'/projects/{other["id"]}')+'/reports').json()==[]
    draft=client.post(url+f'/reports/{rid}/lesson-draft',json={'approved':True}); assert draft.status_code==200,draft.text
    assert draft.json()['status']=='draft' and 'Possible import failure' not in draft.json()['body']
    with SessionLocal() as db:
        db.get(RecordedTest,tid).output='changed'; db.commit()
    assert not client.get(url+'/reports').json()[0]['current']
    assert client.post(path+'/analyze',json=req).status_code==409
    assert client.post(url+f'/reports/{rid}/lesson-draft',json={'approved':True}).status_code==409
    assert len(calls)==1


@pytest.mark.parametrize('answer',[{'hypotheses':[{'category':'resource','evidence':['import'],'explanation':'invented','verification':'check'}]}, {'hypotheses':[{'category':'dependency','evidence':['invented'],'explanation':'invented','verification':'check'}]}, {'hypotheses':[]}])
def test_invalid_diagnostic(monkeypatch,answer):
    _,_,_,url,path,req=setup_failure()
    async def fake(*a,**kw): return json.dumps(answer)
    monkeypatch.setattr(la,'complete',fake)
    assert client.post(path+'/analyze',json=req).status_code==502
    assert client.get(url+'/reports').json()==[]


def test_semantic_review_scope_and_staleness(monkeypatch):
    p,profile=project_and_profile(); pid=p['id']; other,_=project_and_profile(); url=f'/api/learning-analysis/projects/{pid}'
    def entry(project_id,body):
        r=client.post(f'/api/projects/{project_id}/knowledge',json={'kind':'practice','title':'rule','body':body,'source':'manual'}); assert r.status_code==200,r.text
        return r.json()['id']
    a=entry(pid,'Always use Python 3.12.'); b=entry(pid,'Python 3.12 must never be used.'); c=entry(other['id'],'Private rule')
    path=url+f'/compare/{a}/{b}'
    req={'profile_id':profile,'approved':True,'fingerprint':client.get(path+'/preview').json()['fingerprint']}
    calls=[]
    async def fake(*args,**kw):
        calls.append(1); return json.dumps({'relation':'conflict','explanation':'Opposite instructions','conditions_to_check':'Verify same environment and release'})
    monkeypatch.setattr(la,'complete',fake)
    assert client.get(url+f'/compare/{a}/{c}/preview').status_code==404
    assert client.post(path,json=req|{'approved':False}).status_code==403
    r=client.post(path,json=req); assert r.status_code==200,r.text
    assert r.json()['result']['relation']=='conflict'
    with SessionLocal() as db:
        assert db.get(Knowledge,a).status=='draft' and db.get(Knowledge,b).status=='draft'
        db.get(Knowledge,b).body='changed'; db.commit()
    assert client.post(path,json=req).status_code==409
    req['fingerprint']=client.get(path+'/preview').json()['fingerprint']
    with SessionLocal() as db:
        db.get(AIProfile,profile).base_url='https://example.com/v1'; db.commit()
    assert client.post(path,json=req).status_code==403
    assert len(calls)==1


def test_source_changes_during_model_call(monkeypatch):
    pid,profile,tid,url,path,req=setup_failure()
    async def fake(*a,**kw):
        with SessionLocal() as db:
            db.get(RecordedTest,tid).output='new evidence'; db.commit()
        return json.dumps({'hypotheses':[{'category':'dependency','evidence':['import'],'explanation':'possible','verification':'reproduce'}]})
    monkeypatch.setattr(la,'complete',fake)
    assert client.post(path+'/analyze',json=req).status_code==409
    assert client.get(url+'/reports').json()==[]


def test_comparison_sensitive_content_never_sent(monkeypatch):
    p,profile=project_and_profile(); pid=p['id']; url=f'/api/learning-analysis/projects/{pid}'
    ids=[]
    for body in ('password=synthetic-secret-999','normal text'):
        r=client.post(f'/api/projects/{pid}/knowledge',json={'kind':'practice','title':'review','body':body,'source':'manual'})
        ids.append(r.json()['id'])
    path=url+f'/compare/{ids[0]}/{ids[1]}'
    async def forbidden(*a,**kw): pytest.fail('Sensitive text sent')
    monkeypatch.setattr(la,'complete',forbidden)
    req={'profile_id':profile,'approved':True,'fingerprint':client.get(path+'/preview').json()['fingerprint']}
    assert client.post(path,json=req).status_code==409
    assert client.get(url+'/reports').json()==[]

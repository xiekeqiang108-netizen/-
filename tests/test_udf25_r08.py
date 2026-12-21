"""Failure-bound repair: real API/SQLite with Docker/model substitutes."""
import json
import pytest
from app.udf25 import isolated_runner as runner, local_repair_model as lm, failure_repair as fr
from test_udf25_r07 import enabled, clean_test_records
from test_udf25_r07b import failure
from test_udf25_r06d import setup_chain, preview as iter_preview, save
from test_udf25_r06e import response_from_message
from test_udf25_r06c import run
from test_udf25_authorization import client, preview, decide
from test_udf25_r05 import pre,take

@pytest.fixture(autouse=True)
def model(monkeypatch):
    monkeypatch.setenv('UDF_R06C_ENABLE','1')
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')
    monkeypatch.setattr(lm,'MAX_DAILY',100)


def execute(pid,issue,path,parent,monkeypatch,code=1,unresolved=False):
    ap=path+'/workspace-authorization'
    prior=client.get(ap).json()['intents']
    if prior:
        # R04 prevents a second approval until the previous authorization expires.
        t=max(i['plan']['expires_at'] for i in prior)+1
        monkeypatch.setattr(runner.auth,'now',lambda:t)
    p=preview(ap,parent)
    assert decide(ap,p).status_code==200
    q=pre(ap,p).json(); receipt=take(ap,p,q).json(); failure(monkeypatch,code)
    if unresolved: runner.reserve(pid,issue,p['id'],receipt['fingerprint'])
    else: runner.run(pid,issue,p['id'],receipt['fingerprint'])
    x=client.get(ap+'/'+p['id']+'/run-diagnosis'); assert x.status_code==200,x.text
    return p,x.json()


def setup(tmp_path,monkeypatch,code=1,unresolved=False):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    p,d=execute(pid,issue,path,root,monkeypatch,code,unresolved)
    body=dict(parent_revision=root,paths=['main.py'],failure_grant=p['id'],failure_fingerprint=d['fingerprint'])
    return pid,issue,path,route,root,p,d,body


def plan(path,body):
    r=client.post(path+'/repair-model/preview',json=body);assert r.status_code==200,r.text;return r.json()


def stub(monkeypatch,value=2):
    async def model(cfg,msg): return response_from_message(msg,value)
    monkeypatch.setattr(lm,'request_model',model)


def test_failure_to_next_candidate(tmp_path,monkeypatch,enabled):
    pid,issue,path,route,root,p,d,body=setup(tmp_path,monkeypatch)
    x=plan(path,body); ev=x['plan']['failure_evidence']; assert ev['revision']==root
    assert ev['result_fingerprint']==d['result_fingerprint']
    assert json.loads(x['messages'][1]['content'])['failure_evidence']==ev
    assert 'private value ABC' not in json.dumps(x)
    stub(monkeypatch);r=run(path+'/repair-model',x);assert r.status_code==200,r.text
    out=r.json();assert out['receipt']['failure_evidence']==ev
    b=out['draft']; q=iter_preview(route,b); assert save(route,b,q).status_code==200
    assert client.get(route).json()['head']==q['revision']
    assert not q['execution_allowed']


def test_duplicate_evidence_and_confirmation(tmp_path,monkeypatch,enabled):
    _,_,path,_,_,_,_,body=setup(tmp_path,monkeypatch)
    a=plan(path,body);b=plan(path,body);stub(monkeypatch)
    assert run(path+'/repair-model',a,confirmed=False).status_code==409
    assert run(path+'/repair-model',a).status_code==200
    assert run(path+'/repair-model',b).status_code==409
    assert client.post(path+'/repair-model/preview',json=body).status_code==409


def test_revoked_during(tmp_path,monkeypatch,enabled):
    _,_,path,_,_,p,_,body=setup(tmp_path,monkeypatch);a=plan(path,body)
    async def revoke(cfg,msg):
        assert decide(path+'/workspace-authorization',p,'revoke').status_code==200
        return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',revoke)
    out=run(path+'/repair-model',a).json();assert out['receipt']['state']=='stale' and out['draft'] is None
    assert client.post(path+'/repair-model/preview',json=body).status_code==409


def test_revocation_after_model_blocks_save(tmp_path,monkeypatch,enabled):
    _,_,path,route,_,p,_,body=setup(tmp_path,monkeypatch);a=plan(path,body);stub(monkeypatch)
    b=run(path+'/repair-model',a).json()['draft'];q=iter_preview(route,b)
    assert decide(path+'/workspace-authorization',p,'revoke').status_code==200
    assert save(route,b,q).status_code==409

@pytest.mark.parametrize('code,unresolved',[(5,False),(0,False),(1,True)])
def test_ineligible_results(tmp_path,monkeypatch,enabled,code,unresolved):
    _,_,path,_,_,_,_,body=setup(tmp_path,monkeypatch,code,unresolved)
    assert client.post(path+'/repair-model/preview',json=body).status_code==409


def test_superseded_evidence_and_wrong_fingerprint(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root,_,_,body=setup(tmp_path,monkeypatch)
    assert client.post(path+'/repair-model/preview',json={**body,'failure_fingerprint':'0'*64}).status_code==409
    a=plan(path,body);execute(pid,issue,path,root,monkeypatch,code=0)
    stub(monkeypatch);assert run(path+'/repair-model',a).status_code==409


def test_repeated_signal_stop(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root,_,_,body=setup(tmp_path,monkeypatch);stub(monkeypatch)
    for i in range(2):
        a=plan(path,body);assert run(path+'/repair-model',a).status_code==200
        p,d=execute(pid,issue,path,root,monkeypatch)
        body.update(failure_grant=p['id'],failure_fingerprint=d['fingerprint'])
    x=client.post(path+'/repair-model/preview',json=body);assert x.status_code==409 and '同类' in x.text


def test_task_limit_counts_failed_attempts(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root,_,_,body=setup(tmp_path,monkeypatch)
    monkeypatch.setattr(fr,'MAX_ATTEMPTS',1)
    async def bad(cfg,msg): return {}
    monkeypatch.setattr(lm,'request_model',bad)
    a=plan(path,body);assert run(path+'/repair-model',a).json()['receipt']['state']=='invalid'
    p,d=execute(pid,issue,path,root,monkeypatch)
    body.update(failure_grant=p['id'],failure_fingerprint=d['fingerprint'])
    assert client.post(path+'/repair-model/preview',json=body).status_code==409


def test_deleted_model_attempt_does_not_reset_budget(tmp_path,monkeypatch,enabled):
    from app.db import SessionLocal
    _,_,path,_,_,_,_,body=setup(tmp_path,monkeypatch)
    a=plan(path,body);stub(monkeypatch);assert run(path+'/repair-model',a).status_code==200
    with SessionLocal() as db:
        db.delete(db.get(lm.ModelAttempt,a['id']));db.commit()
    x=client.post(path+'/repair-model/preview',json=body)
    assert x.status_code==409 and '历史不完整' in x.text


def test_two_failure_driven_rounds_inherit_previous_candidate(tmp_path,monkeypatch,enabled):
    pid,issue,path,route,root,_,_,body=setup(tmp_path,monkeypatch)
    stub(monkeypatch,2);a=plan(path,body);b=run(path+'/repair-model',a).json()['draft']
    q=iter_preview(route,b);assert save(route,b,q).status_code==200
    parent=q['revision'];p,d=execute(pid,issue,path,parent,monkeypatch)
    body.update(parent_revision=parent,failure_grant=p['id'],failure_fingerprint=d['fingerprint'])
    a=plan(path,body);assert 'return 2' in json.loads(a['messages'][1]['content'])['context']['files'][0]['content']
    stub(monkeypatch,3);b=run(path+'/repair-model',a).json()['draft'];q=iter_preview(route,b)
    assert save(route,b,q).status_code==200
    history=client.get(route).json()['history'];assert len(history)==2 and history[1]['parent']==parent

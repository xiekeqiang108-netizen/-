"""R12B evidence adapter; real database/API with model and Docker substitutes."""
import json
import subprocess
import pytest
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25 import cumulative_test as ct, cumulative_repair as cr, local_repair_model as lm
from test_udf25_r11e import project, approved, FakeDocker, enabled, isolated_test_history
from test_udf25_r11d import repair, merge, request, files
from test_udf25_r08d import evidence as static_evidence
from test_udf25_r06c import run, envelope
from test_v20 import client

@pytest.fixture(autouse=True)
def model(monkeypatch):
    monkeypatch.setenv('UDF_R06C_ENABLE','1');monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')
    monkeypatch.setattr(lm,'MAX_DAILY',100)


def failed(monkeypatch,pid,i,url,rev,code=1):
    p=approved(url,rev)
    monkeypatch.setattr(FakeDocker,'execute',lambda *a:subprocess.CompletedProcess([],code,'E ImportError private raw line',''))
    ct.run(pid,i,p['id'],p['fingerprint'])
    return next(x for x in client.get(url+'/cumulative-tests').json()['tests'] if x['id']==p['id'])


def options(url,t):return client.get(url+'/cumulative-tests/'+t['id']+'/repair-options')

def setup_failure(monkeypatch):
    pid,i,url,v,routes,a=project();t=failed(monkeypatch,pid,i,url,v)
    opt=options(url,t);assert opt.status_code==200,opt.text
    return pid,i,url,v,routes,a,t,opt.json()


def body(t,a,paths=None):return dict(parent_revision=a,paths=paths or ['main.py'],cumulative_test_id=t['id'],cumulative_test_fingerprint=t['fingerprint'])

def plan(route,b):
    q=client.post(route+'/repair-model/preview',json=b);assert q.status_code==200,q.text;return q.json()


def stub(monkeypatch):
    async def respond(cfg,msg):
        info=json.loads(msg[1]['content']);f=info['context']['files'][0]
        return envelope(dict(paths=[f['path']],context_fingerprint=info['context_fingerprint'],diagnosis='unverified hypothesis',edits=[dict(path=f['path'],before_sha256=f['before_sha256'],content='print(4)\n')]))
    monkeypatch.setattr(lm,'request_model',respond)


def test_evidence_to_model_save_merge_and_retest(enabled,monkeypatch):
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py']
    assert not opt['automatic_task_creation'] and opt['manual_selection_required'] and not opt['acceptance_allowed']
    assert opt['evidence']['signals']==['import_signal'] and 'private raw line' not in json.dumps(opt)
    main=next(x for x in opt['choices'] if x['parent_revision']==a)
    assert 'main.py' in main['paths'] and 'core.py' not in main['paths']
    q=plan(route,body(t,a));ev=q['plan']['cumulative_failure_evidence']
    msg=json.loads(q['messages'][1]['content']);assert msg['cumulative_failure_evidence']==ev and ev['cumulative_revision']==v
    assert msg['context']['files'][0]['content']=='print(2)\n'
    stub(monkeypatch);out=run(route+'/repair-model',q);assert out.status_code==200,out.text
    data=out.json();assert data['receipt']['state']=='success' and data['receipt']['cumulative_failure_evidence']==ev
    b=data['draft'];p=client.post(route+'/repair-iteration/preview',json=b);assert p.status_code==200,p.text
    s=client.post(route+'/repair-iteration/save',json={**b,'approval':p.json()['approval'],'confirmed':True});assert s.status_code==200,s.text
    assert options(url,t).status_code==409
    static_evidence(route+'/independent-acceptance')
    v2=merge(url,request(main['issue'],v,s.json()['revision']))
    assert files(client.get(url+'/revisions/'+v2).content)['core.py']==b'def f(): return 3\n'
    assert files(client.get(url+'/revisions/'+v2).content)['main.py']==b'print(4)\n'
    def create(self,start,directory):
        assert (directory/'main.py').read_text()=='print(4)\n';assert (directory/'core.py').read_text()=='def f(): return 3\n';return 'b'*64
    monkeypatch.setattr(FakeDocker,'create',create)
    new=failed(monkeypatch,pid,i,url,v2,code=0);assert new['state']=='exit_zero_unverified' and not new['acceptance_allowed']
    assert options(url,new).status_code==409


def test_stale_conflict_cross_project_and_auth(enabled,monkeypatch):
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py']
    assert TestClient(app).get(url+'/cumulative-tests/'+t['id']+'/repair-options').status_code==401
    assert client.post(route+'/repair-model/preview',json=body(t,a,['core.py'])).status_code==409
    assert client.post(route+'/repair-model/preview',json={**body(t,a),'cumulative_test_fingerprint':'0'*64}).status_code==409
    assert client.post(route+'/repair-model/preview',json={**body(t,a),'failure_grant':'0'*64}).status_code==409
    _,_,url2,_,routes2,a2=project()
    assert options(url2,t).status_code==404
    assert client.post(routes2['main.py']+'/repair-model/preview',json=body(t,a2)).status_code==409


def test_replay_budget_and_newer_test(enabled,monkeypatch):
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py']
    q=plan(route,body(t,a));q2=plan(route,body(t,a));stub(monkeypatch)
    other=next(x for x in opt['choices'] if x['issue_path']=='core.py')
    q3=plan(routes['core.py'],body(t,other['parent_revision'],['core.py']))
    assert run(route+'/repair-model',q).json()['receipt']['state']=='success'
    assert run(route+'/repair-model',q2).status_code==409
    assert run(routes['core.py']+'/repair-model',q3).status_code==409
    assert options(url,t).json()['blocker']
    t2=failed(monkeypatch,pid,i,url,v);assert options(url,t).status_code==409
    q=plan(route,body(t2,a));assert run(route+'/repair-model',q).json()['receipt']['state']=='success'
    t3=failed(monkeypatch,pid,i,url,v);assert options(url,t3).json()['blocker']
    assert client.post(route+'/repair-model/preview',json=body(t3,a)).status_code==409


def test_newer_test_blocks_pending_and_saved_receipt(enabled,monkeypatch):
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py']
    q=plan(route,body(t,a));stub(monkeypatch);b=run(route+'/repair-model',q).json()['draft']
    p=client.post(route+'/repair-iteration/preview',json=b);assert p.status_code==200,p.text
    t2=failed(monkeypatch,pid,i,url,v)
    assert client.post(route+'/repair-iteration/save',json={**b,'approval':p.json()['approval'],'confirmed':True}).status_code==409
    q=plan(route,body(t2,a));failed(monkeypatch,pid,i,url,v,code=0)
    assert run(route+'/repair-model',q).status_code==409


def test_state_changes_during_model(enabled,monkeypatch):
    from test_udf25_r08b import toggle
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py'];q=plan(route,body(t,a))
    async def respond(cfg,msg):
        assert toggle(route,'pause').status_code==200
        info=json.loads(msg[1]['content']);f=info['context']['files'][0]
        return envelope(dict(paths=['main.py'],context_fingerprint=info['context_fingerprint'],diagnosis='unverified',edits=[dict(path='main.py',before_sha256=f['before_sha256'],content='print(4)\n')]))
    monkeypatch.setattr(lm,'request_model',respond)
    out=run(route+'/repair-model',q).json();assert out['receipt']['state']=='stale' and out['draft'] is None


def test_corrupted_result_and_deleted_model_history(enabled,monkeypatch):
    pid,i,url,v,routes,a,t,opt=setup_failure(monkeypatch);route=routes['main.py'];q=plan(route,body(t,a))
    with SessionLocal() as db:db.delete(db.get(lm.ModelAttempt,q['id']));db.commit()
    assert options(url,t).json()['blocker']
    assert client.post(route+'/repair-model/preview',json=body(t,a)).status_code==409
    # Restore only the deliberately deleted preview audit for test isolation.
    from sqlalchemy import delete
    from app.models import AuditLog
    with SessionLocal() as db:
        db.execute(delete(AuditLog).where(AuditLog.action=='import.repair_model_preview_r06c',AuditLog.detail==q['fingerprint']))
        row=db.get(ct.CumulativeTest,t['id']);row.fingerprint='0'*64;db.commit()
    assert options(url,t).status_code==409


def test_fixed_path_policy_and_non_failure(enabled,monkeypatch):
    assert all(not cr.production_path(p) for p in ['tests/foo.py','test_foo.py','foo_test.py','a/conftest.py','schema.sql','TESTS/a.py','test.py','tests.py','pytest_plugins.py'])
    pid,i,url,v,routes,a=project();t=failed(monkeypatch,pid,i,url,v,code=5)
    assert options(url,t).status_code==409
    assert client.post(routes['main.py']+'/repair-model/preview',json=body(t,a)).status_code==409


def test_project_total_budget(enabled,monkeypatch):
    pid,i,url,v,routes,a=project();route=routes['main.py'];stub(monkeypatch)
    for idx,label in enumerate(['AssertionError','ImportError','SyntaxError','ValueError','TypeError','PermissionError']):
        p=approved(url,v)
        monkeypatch.setattr(FakeDocker,'execute',lambda *args:subprocess.CompletedProcess([],1,'E '+label,'') )
        ct.run(pid,i,p['id'],p['fingerprint'])
        t=next(x for x in client.get(url+'/cumulative-tests').json()['tests'] if x['id']==p['id'])
        if idx<cr.MAX_ATTEMPTS:
            q=plan(route,body(t,a));assert run(route+'/repair-model',q).json()['receipt']['state']=='success'
        else:
            assert options(url,t).json()['blocker']
            assert client.post(route+'/repair-model/preview',json=body(t,a)).status_code==409

"""R08C real API/SQLite; Docker substitute."""
from concurrent.futures import ThreadPoolExecutor
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.knowledge import Knowledge
from app.udf25 import remediation_learning as learn
from test_udf25_r08 import setup,execute,model
from test_udf25_r07 import enabled,clean_test_records
from test_udf25_authorization import client,decide
from test_udf25_r06d import draft,preview as iter_preview,save


def context(pid):
    r=client.get(f'/api/projects/{pid}/knowledge/context');assert r.status_code==200,r.text
    return r.json()


def shared_baseline(pid):
    # This suite may follow tests which deliberately publish shared revisions.
    ids = context(pid)['ids']
    with SessionLocal() as db:
        for kid in ids:
            entry = db.get(Knowledge, kid)
            assert entry.project_id is None and entry.status == 'approved'
    return ids


def prepare(tmp_path,monkeypatch):
    pid,issue,path,route,root,p,d,_=setup(tmp_path,monkeypatch)
    url=path+'/learning';body=dict(grant=p['id'],revision=root,diagnosis=d['fingerprint'])
    x=client.post(url+'/preview',json=body);assert x.status_code==200,x.text
    return pid,path,route,root,p,url,body,x.json()


def approve(url,body,x,**kw):
    return client.post(url,json=dict(body,fingerprint=x['fingerprint'],confirmed=True)|kw)


def test_approved_private_observation_and_revoke(tmp_path,monkeypatch,enabled):
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    shared_baseline(pid)
    assert not x['plan']['root_cause_verified'] and not x['plan']['successful_fix_verified']
    assert 'private value ABC' not in str(x)
    assert approve(url,body,x,confirmed=False).status_code==409
    assert approve(url,body,x,global_scope=True).status_code==422
    assert TestClient(app).post(url,json=dict(body,fingerprint=x['fingerprint'],confirmed=True)).status_code==401
    r=approve(url,body,x);assert r.status_code==200,r.text;kid=r.json()['knowledge_id']
    assert kid in context(pid)['ids']
    assert approve(url,body,x).status_code==409
    assert decide(path+'/workspace-authorization',p,'revoke').status_code==200
    assert kid in context(pid)['excluded_invalid_ids'] and kid not in context(pid)['ids']


def test_advance_and_withdraw(tmp_path,monkeypatch,enabled):
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    d=draft(route,root,2);q=iter_preview(route,d);assert save(route,d,q).status_code==200
    assert kid in context(pid)['ids']
    row=client.get(url).json()['observations'][0];assert row['valid_for_retrieval']
    w=url+'/'+p['id']+'/withdraw';b=dict(fingerprint=row['fingerprint'],confirmed=True)
    assert client.post(w,json=b).status_code==200
    assert kid not in context(pid)['ids']
    assert client.post(w,json=b).status_code==409
    assert client.get(url).json()['observations'][0]['status']=='withdrawn'


def test_tamper_missing_provenance(tmp_path,monkeypatch,enabled):
    pid,path,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    with SessionLocal() as db:
        db.delete(db.get(learn.Observation,p['id']));db.get(Knowledge,kid).source='renamed';db.commit()
    assert kid in context(pid)['excluded_invalid_ids']


def test_tamper_body_and_scope(tmp_path,monkeypatch,enabled):
    pid,path,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    with SessionLocal() as db:
        k=db.get(Knowledge,kid);k.body='verified fix';k.project_id=None;db.commit()
    assert kid in context(pid)['excluded_invalid_ids']


def test_current_evidence_and_concurrent_confirmation(tmp_path,monkeypatch,enabled):
    pid,path,_,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    issue=x['plan']['issue_id']
    p,d=execute(pid,issue,path,root,monkeypatch,code=1)
    assert approve(url,body,x).status_code==409
    b=dict(grant=p['id'],revision=root,diagnosis=d['fingerprint']);q=client.post(url+'/preview',json=b).json()
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda _:approve(url,b,q).status_code,range(2)))==[200,409]


def test_no_success_as_learning(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root,p,d,_=setup(tmp_path,monkeypatch,code=0)
    assert client.post(path+'/learning/preview',json=dict(grant=p['id'],revision=root,diagnosis=d['fingerprint'])).status_code==409


def test_reserved_source_and_no_revision(tmp_path,monkeypatch,enabled):
    pid,_,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    base=f'/api/projects/{pid}/knowledge'
    entry=dict(kind='error',title='x',body='y',source=learn.PREFIX+p['id'])
    assert client.post(base,json=entry).status_code==409
    assert client.post(base,json=dict(entry,source='manual',previous_id=kid)).status_code==409


def test_deleted_observation_does_not_allow_replay(tmp_path,monkeypatch,enabled):
    pid,path,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    with SessionLocal() as db:
        db.delete(db.get(learn.Observation,p['id']));db.get(Knowledge,kid).source='renamed';db.commit()
    assert client.post(url+'/preview',json=body).status_code==409
    assert kid in context(pid)['excluded_invalid_ids']


def test_private_scope_and_pause(tmp_path,monkeypatch,enabled):
    from test_udf25_r06d import setup_chain
    from test_udf25_r08b import toggle
    pid,path,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    pid2,issue2,path2,_,_=setup_chain(tmp_path,monkeypatch)
    assert kid not in context(pid2)['ids']
    assert client.get(path2+'/learning').json()['observations']==[]
    assert client.post(path2+'/learning/preview',json=body).status_code in (404,409)
    assert toggle(path,'pause').status_code==200
    assert kid in context(pid)['excluded_invalid_ids']
    assert toggle(path,'resume').status_code==200
    assert kid in context(pid)['excluded_invalid_ids']


def test_approval_atomic_rollback(tmp_path,monkeypatch,enabled):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    import pytest
    pid,path,_,_,p,url,body,x=prepare(tmp_path,monkeypatch)
    before = shared_baseline(pid)
    def fail(session,ctx):
        if any(isinstance(r,learn.Observation) for r in session.new): raise RuntimeError('injected observation failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected observation failure'): approve(url,body,x)
    finally: event.remove(Session,'after_flush',fail)
    assert shared_baseline(pid) == before
    assert client.get(url).json()['observations']==[]
    assert approve(url,body,x).status_code==200


def model_preview(path,root,kid):
    return client.post(path+'/repair-model/preview',json={'parent_revision':root,'paths':['main.py'],'observation_ids':[kid]})


def test_explicit_model_reference_and_receipt(tmp_path,monkeypatch,enabled):
    import json
    from app.udf25 import local_repair_model as lm
    from test_udf25_r06c import run
    from test_udf25_r06e import response_from_message
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    a=model_preview(path,root,kid);assert a.status_code==200,a.text;a=a.json()
    refs=a['plan']['observation_refs'];assert refs[0]['knowledge_id']==kid
    sent=json.loads(a['messages'][1]['content'])['reviewed_observations'][0]
    assert sent['signals']==x['plan']['signals'] and sent['root_cause_verified'] is False
    assert 'private value ABC' not in str(a)
    async def fake(cfg,msg):
        assert msg==a['messages'];return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',fake)
    out=run(path+'/repair-model',a).json();assert out['receipt']['state']=='success' and out['receipt']['observation_refs']==refs
    q=iter_preview(route,out['draft']);assert save(route,out['draft'],q).status_code==200
    assert kid in context(pid)['ids']


def test_model_reference_stale_before_and_during_request(tmp_path,monkeypatch,enabled):
    from app.udf25 import local_repair_model as lm
    from test_udf25_r06c import run
    from test_udf25_r06e import response_from_message
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    a=model_preview(path,root,kid).json();b=model_preview(path,root,kid).json()
    async def fake(cfg,msg):
        assert decide(path+'/workspace-authorization',p,'revoke').status_code==200
        return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',fake)
    out=run(path+'/repair-model',a).json();assert out['receipt']['state']=='stale' and out['draft'] is None
    assert run(path+'/repair-model',b).status_code==409


def test_model_reference_withdrawal_before_candidate_save(tmp_path,monkeypatch,enabled):
    from app.udf25 import local_repair_model as lm
    from test_udf25_r06c import run
    from test_udf25_r06e import response_from_message
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id'];a=model_preview(path,root,kid).json()
    async def fake(cfg,msg):return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',fake)
    out=run(path+'/repair-model',a).json();q=iter_preview(route,out['draft'])
    row=client.get(url).json()['observations'][0]
    assert client.post(url+'/'+p['id']+'/withdraw',json=dict(fingerprint=row['fingerprint'],confirmed=True)).status_code==200
    assert save(route,out['draft'],q).status_code==409


def test_model_reference_other_project_or_no_parent(tmp_path,monkeypatch,enabled):
    from test_udf25_r06d import setup_chain
    pid,path,route,root,p,url,body,x=prepare(tmp_path,monkeypatch)
    kid=approve(url,body,x).json()['knowledge_id']
    pid2,issue2,path2,_,root2=setup_chain(tmp_path,monkeypatch)
    assert model_preview(path2,root2,kid).status_code==409
    assert client.post(path+'/repair-model/preview',json={'paths':['main.py'],'observation_ids':[kid]}).status_code==409
    assert client.post(path+'/repair-model/preview',json={'parent_revision':root,'paths':['main.py'],'observation_ids':[kid,kid]}).status_code==422

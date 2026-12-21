import json
import pytest
from sqlalchemy import select
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import local_repair_model as lm
from test_udf25_r06c import enabled, envelope, run
from test_udf25_r06d import setup_chain, draft, preview, save
from test_v20 import client


def plan(path,parent):
    r=client.post(path+'/repair-model/preview',json={'parent_revision':parent,'paths':['main.py']})
    assert r.status_code==200,r.text
    return r.json()


def response_from_message(msg,value):
    info=json.loads(msg[1]['content']); c=info['context']; f=c['files'][0]
    return envelope(dict(paths=['main.py'],context_fingerprint=info['context_fingerprint'],diagnosis='待验证根因',edits=[dict(path='main.py',before_sha256=f['before_sha256'],content=f'def run():\n    return {value}\n')]))


def test_model_two_rounds_with_receipts(tmp_path,monkeypatch,enabled):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    parent=root
    for old,new in [(1,2),(2,3)]:
        p=plan(path,parent)
        assert f'return {old}' in json.loads(p['messages'][1]['content'])['context']['files'][0]['content']
        async def stub(cfg,msg): return response_from_message(msg,new)
        monkeypatch.setattr(lm,'request_model',stub)
        r=run(path+'/repair-model',p);assert r.status_code==200,r.text
        x=r.json();assert x['receipt']['state']=='success';assert x['draft']['model_attempt_id']==p['id']
        body=x['draft']; q=preview(route,body);assert q['model_called'] and q['model_receipt']['attempt_id']==p['id']
        assert save(route,body,q).status_code==200
        with SessionLocal() as db:
            log=db.scalar(select(AuditLog).where(AuditLog.action=='import.repair_model_iteration_used_r06e',AuditLog.target==p['id']))
            assert json.loads(log.detail)['revision']==q['revision']
        parent=q['revision']
    assert client.get(route).json()['head']==parent


def test_parent_advanced_before_request(tmp_path,monkeypatch,enabled):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch); p=plan(path,root)
    b=draft(route,root,2);assert save(route,b,preview(route,b)).status_code==200
    async def forbidden(*args): pytest.fail('stale plan sent')
    monkeypatch.setattr(lm,'request_model',forbidden)
    assert run(path+'/repair-model',p).status_code==409
    assert client.post(path+'/repair-model/preview',json={'parent_revision':root,'paths':['main.py']}).status_code==409


def test_parent_advanced_during_request(tmp_path,monkeypatch,enabled):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch); p=plan(path,root)
    b=draft(route,root,2);q=preview(route,b)
    async def stub(cfg,msg):
        assert save(route,b,q).status_code==200
        return response_from_message(msg,3)
    monkeypatch.setattr(lm,'request_model',stub)
    x=run(path+'/repair-model',p).json();assert x['receipt']['state']=='stale' and x['draft'] is None


def test_receipt_rejects_changed_draft_and_downgraded_approval(tmp_path,monkeypatch,enabled):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch);p=plan(path,root)
    async def stub(cfg,msg):return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',stub)
    b=run(path+'/repair-model',p).json()['draft'];q=preview(route,b)
    assert client.post(route+'/preview',json={**b,'diagnosis':'changed'}).status_code==409
    assert client.post(route+'/preview',json={**b,'model_attempt_id':'0'*64}).status_code in (404,409)
    offline={k:v for k,v in b.items() if k!='model_attempt_id'}
    assert save(route,offline,q).status_code==409
    assert save(route,b,q).status_code==200
    assert save(route,b,q).status_code==409


def test_receipt_tamper_and_cross_task(tmp_path,monkeypatch,enabled):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch);p=plan(path,root)
    async def stub(cfg,msg):return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',stub)
    b=run(path+'/repair-model',p).json()['draft'];q=preview(route,b)
    _,_,_,other_route,other_root=setup_chain(tmp_path,monkeypatch)
    other=draft(other_route,other_root,2)
    assert client.post(other_route+'/preview',json={**other,'model_attempt_id':p['id']}).status_code in (404,409)
    with SessionLocal() as db:
        row=db.get(lm.ModelAttempt,p['id']);r=json.loads(row.receipt);r['draft_sha256']='0'*64;row.receipt=lm.canonical(r);db.commit()
    assert save(route,b,q).status_code==409


def test_saved_model_receipt_audit_missing_blocks_chain(tmp_path,monkeypatch,enabled):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch);p=plan(path,root)
    async def stub(cfg,msg):return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',stub)
    b=run(path+'/repair-model',p).json()['draft'];q=preview(route,b)
    assert save(route,b,q).status_code==200
    assert client.get(route).json()['history'][0]['model_receipt']['attempt_id']==p['id']
    with SessionLocal() as db:
        log=db.scalar(select(AuditLog).where(AuditLog.action=='import.repair_model_iteration_used_r06e',AuditLog.target==p['id']))
        db.delete(log);db.commit()
    assert client.get(route).status_code==409
    assert client.post(path+'/repair-model/preview',json={'parent_revision':q['revision'],'paths':['main.py']}).status_code==409

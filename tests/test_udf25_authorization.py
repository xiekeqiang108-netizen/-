from local_http import TestClient
from app.main import app
from app.udf25 import authorization as auth
from app.db import SessionLocal
from app.models import AuditLog
from sqlalchemy import select, func, event
from sqlalchemy.orm import Session
import pytest
from test_udf25_workspace_api import task, archive, isolated_workspace, client
from test_import_issue_review import approve as review_approve


def prepared(tmp_path, monkeypatch):
    isolated_workspace(tmp_path,monkeypatch)
    pid,issue,path=task()
    raw=archive('main.py','def run(): return 42\n')
    p=client.post(path+'/workspace/preview',content=raw,headers={'Content-Type':'application/zip'}).json()
    assert client.post(path+'/workspace',content=raw,headers={'Content-Type':'application/zip','X-UDF-Approval':p['approval']}).status_code==200
    return pid,issue,path+'/workspace-authorization',p['revision']

def preview(path,rev):
    r=client.post(path+'/preview',json={'revision':rev,'ttl_seconds':300})
    assert r.status_code==200,r.text
    return r.json()

def decide(path,p,action='approve',**overrides):
    return client.post(path+'/'+p['id']+'/'+action,json={'fingerprint':p['fingerprint'],'confirmed':True}|overrides)

def test_approval_revoke_replay(tmp_path,monkeypatch):
    _,_,path,rev=prepared(tmp_path,monkeypatch)
    p=preview(path,rev)
    assert client.get(path).json()['intents'][0]['state']=='pending_confirmation'
    r=decide(path,p); assert r.status_code==200,r.text
    d=r.json(); assert d['state']=='approved_pending_runner' and d['execution_allowed'] is False and d['runner_connected'] is False
    assert decide(path,p).status_code==409
    q=preview(path,rev); assert decide(path,q).status_code==409
    assert decide(path,p,'revoke',fingerprint='0'*64).status_code==409
    assert decide(path,p,'revoke').json()['state']=='revoked'
    assert decide(path,p,'revoke').status_code==409
    assert decide(path,q).status_code==200

def test_confirmation_and_expiry(tmp_path,monkeypatch):
    _,_,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    assert decide(path,p,confirmed=False).status_code==409
    assert decide(path,p,fingerprint='0'*64).status_code==409
    assert decide(path,p,command='pytest').status_code==422
    assert client.post(path+'/preview',json={'revision':'0'*64}).status_code==409
    monkeypatch.setattr(auth,'now',lambda:p['plan']['created_at']+300)
    assert decide(path,p).status_code==409
    assert client.get(path).json()['intents'][0]['state']=='expired'

def test_expiration_after_approval(tmp_path,monkeypatch):
    _,_,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    assert decide(path,p).status_code==200
    monkeypatch.setattr(auth,'now',lambda:p['plan']['created_at']+300)
    assert client.get(path).json()['intents'][0]['state']=='expired'
    monkeypatch.setattr(auth,'now',lambda:p['plan']['created_at']-1)
    assert client.get(path).json()['intents'][0]['state']=='expired'

def test_stale_review_and_revoke(tmp_path,monkeypatch):
    pid,issue,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    assert decide(path,p).status_code==200
    q=preview(path,rev)
    assert review_approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'人工重新复核撤销'}).status_code==200
    assert {r['state'] for r in client.get(path).json()['intents']}=={'stale'}
    assert decide(path,q).status_code==409
    assert decide(path,p,'revoke').status_code==200

def test_auth_and_cross_project(tmp_path,monkeypatch):
    _,_,path,rev=prepared(tmp_path,monkeypatch); _,_,other,_=prepared(tmp_path,monkeypatch)
    p=preview(path,rev)
    assert TestClient(app).post(path+'/'+p['id']+'/approve',json={'fingerprint':p['fingerprint'],'confirmed':True}).status_code==401
    assert decide(other,p).status_code==404
    assert decide(path,p).status_code==200
    assert decide(other,p,'revoke').status_code==404
    assert client.get(other).json()['intents']==[]

def test_audit_atomic_and_tamper(tmp_path,monkeypatch):
    pid,_,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    def fail(session,context):
        if any(isinstance(r,auth.TestIntent) for r in session.dirty): raise RuntimeError('injected approval failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected approval failure'): decide(path,p)
    finally: event.remove(Session,'after_flush',fail)
    assert client.get(path).json()['intents'][0]['state']=='pending_confirmation'
    assert decide(path,p).status_code==200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action=='import.test_intent_approved_r04',AuditLog.target==str(pid)))==1
        row=db.get(auth.TestIntent,p['id']); row.payload='{}'; db.commit()
    assert client.get(path).status_code==409
    assert decide(path,p,'revoke').status_code==409


def test_state_tamper_and_snapshot_tamper(tmp_path,monkeypatch):
    pid,_,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    with SessionLocal() as db:
        row=db.get(auth.TestIntent,p['id']); row.state='approved'; db.commit()
    assert client.get(path).status_code==409
    with SessionLocal() as db:
        row=db.get(auth.TestIntent,p['id']); row.state='pending'; db.commit()
    assert decide(path,p).status_code==200
    from app.udf25.primary_workspace import PrimarySnapshot
    with SessionLocal() as db:
        snap=db.scalar(select(PrimarySnapshot).where(PrimarySnapshot.project_id==pid)); snap.snapshot=b'bad'; db.commit()
    assert client.get(path).json()['intents'][0]['state']=='stale'


def test_simultaneous_approval_only_one_wins(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    _,_,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev); q=preview(path,rev)
    with ThreadPoolExecutor(2) as pool:
        statuses=list(pool.map(lambda x:decide(path,x).status_code,[p,q]))
    assert sorted(statuses)==[200,409]

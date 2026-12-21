import asyncio
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from app import bootstrap, release, main, model_gateway as gateway
from app.db import SessionLocal, ROOT
from app.models import AIProfile, AuditLog
from test_project_import import upload, archive
from test_v20 import client, project_and_profile


def config():
    return dict(name=uuid4().hex, base_url='http://127.0.0.1:9999/v1', model='local', api_key_env='')


@pytest.mark.parametrize('field,value', [
    ('api_key_env','sk-'+'x'*24), ('api_key_env','UDF_OWNER_TOKEN'),
    ('base_url','https://example.com/v1?token=private'),
    ('base_url','https://test:pass@example.com/v1'),
    ('model','sk-'+'y'*24), ('provider','private-test-value'),
])
def test_profile_rejected_before_persistence(monkeypatch,field,value):
    monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS','{"TEST_MODEL_KEY":"https://example.com"}')
    monkeypatch.setenv('TEST_MODEL_KEY','private-test-value')
    data = config()
    data[field] = value
    response = client.post('/api/ai-profiles', json=data)
    assert response.status_code == 422 and value not in response.text
    with SessionLocal() as db:
        assert not db.scalar(select(AIProfile).where(AIProfile.name==data['name']))
        assert not db.scalar(select(AuditLog).where(AuditLog.target==data['name']))


def test_legacy_profile_hidden():
    data = config()
    saved = client.post('/api/ai-profiles',json=data)
    assert saved.status_code == 200
    pid = saved.json()['id']
    with SessionLocal() as db:
        db.get(AIProfile,pid).model = 'sk-'+'x'*24
        db.commit()
    assert pid not in [r['id'] for r in client.get('/api/ai-profiles').json()]
    assert pid not in [r['profile_id'] for r in gateway.recommend()]


def test_local_prompt_and_echo(monkeypatch):
    secret = 'sk-'+'x'*24
    calls = []
    class Mock:
        def __init__(self, **kw): calls.append(1)
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,url,**kw):
            return gateway.httpx.Response(200,request=gateway.httpx.Request('POST',url),
                json={'choices':[{'message':{'content':secret}}]})
    monkeypatch.setattr(gateway.httpx,'AsyncClient',Mock)
    profile = SimpleNamespace(id=123,**config())
    with pytest.raises(ValueError, match='Unknown project'):
        asyncio.run(gateway.complete(profile,[],project_id=999999999))
    for i,content in enumerate([secret,'hello']):
        with pytest.raises(RuntimeError) as exc:
            asyncio.run(gateway.complete(profile,[dict(role='user',content=content)]))
        assert len(calls)==i and secret not in str(exc.value)
        assert gateway.usage()[0]['status']=='failed' and not gateway.lock.locked()


@pytest.mark.parametrize('cmd',['bootstrap','release'])
def test_import_offline_denied(monkeypatch,tmp_path,cmd):
    slug = 'offline-'+uuid4().hex
    raw = archive([('main.py','x=1')])
    token = upload('import-preview',raw,slug).json()['approval_fingerprint']
    pid = upload('register',raw,slug,token).json()['project_id']
    root = ROOT/'projects'/slug
    root.mkdir(parents=True)
    args = [cmd,str(pid)]
    if cmd == 'release':
        args.extend([str(tmp_path/'export.zip'),'main.py'])
    monkeypatch.setattr(sys,'argv',args+['--confirm-offline'])
    with pytest.raises(HTTPException) as exc:
        (bootstrap._main if cmd=='bootstrap' else release.main)()
    assert exc.value.status_code==409
    assert not list(root.iterdir()) and not (tmp_path/'export.zip').exists()


def test_artifact_transaction():
    pid = project_and_profile()[0]['id']
    with SessionLocal() as db:
        row = main.ProjectArtifact(project_id=pid,artifact_type='prd',title='test',content='demo')
        db.add(row)
        db.commit()
        key = row.id

    def fail(session,*args):
        if any(isinstance(obj,AuditLog) for obj in session.new):
            raise RuntimeError('audit unavailable')

    with SessionLocal() as db:
        event.listen(db,'before_flush',fail)
        with pytest.raises(RuntimeError,match='audit unavailable'):
            main.decide_artifact(pid,key,main.ArtifactDecision(approved=True),db)
        db.rollback()

    gate = Barrier(2,timeout=10)
    def decide(approve):
        with SessionLocal() as db:
            execute = db.execute
            def synchronized(stmt,*args,**kwargs):
                if getattr(stmt,'is_update',False):
                    gate.wait()
                return execute(stmt,*args,**kwargs)
            db.execute = synchronized
            try:
                main.decide_artifact(pid,key,main.ArtifactDecision(approved=approve),db)
                return 200
            except HTTPException as exc:
                return exc.status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(decide,[True,False]))==[200,409]
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.target==str(key),
            AuditLog.action.in_(['ai.artifact_approved','ai.artifact_rejected']))).all()
        assert len(logs)==1 and logs[0].action=='ai.artifact_'+db.get(main.ProjectArtifact,key).status


def test_cancelled_request_releases_lock(monkeypatch):
    class Interrupted:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,*args,**kwargs):
            raise asyncio.CancelledError()
    monkeypatch.setattr(gateway.httpx,'AsyncClient',Interrupted)
    profile = SimpleNamespace(id=456,**config())
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(gateway.complete(profile,[dict(role='user',content='hello')]))
    assert not gateway.lock.locked()
    assert gateway.usage()[0]['status']=='failed'

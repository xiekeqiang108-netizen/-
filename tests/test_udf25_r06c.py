import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from local_http import TestClient
from sqlalchemy import select, func

from app.main import app
from app.db import SessionLocal
from app.udf25 import local_repair_model as lm
from app.udf25.primary_workspace import PrimarySnapshot
from test_udf25_r06 import prepare
from test_import_issue_review import approve
from test_v20 import client


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv('UDF_R06C_ENABLE','1')
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')


def plan(tmp_path,monkeypatch):
    pid,issue,path,route,body=prepare(tmp_path,monkeypatch)
    mpath=path+'/repair-model'
    r=client.post(mpath+'/preview',json={'paths':['main.py']})
    assert r.status_code==200,r.text
    return pid,issue,path,route,body,mpath,r.json()


def envelope(draft):
    return dict(model='test-local:7b',done=True,done_reason='stop',message={'role':'assistant','content':json.dumps(draft)},prompt_eval_count=100,eval_count=80)


def run(mpath,p,**overrides):
    return client.post(mpath+'/'+p['id']+'/run',json={'fingerprint':p['fingerprint'],'confirmed':True,**overrides})


def test_disabled_and_auth(tmp_path,monkeypatch):
    monkeypatch.delenv('UDF_R06C_ENABLE',raising=False)
    _,_,path,_,_=prepare(tmp_path,monkeypatch); mpath=path+'/repair-model'
    assert client.post(mpath+'/preview',json={'paths':['main.py']}).status_code==409
    assert TestClient(app).post(mpath+'/preview',json={'paths':['main.py']}).status_code==401
    monkeypatch.setenv('UDF_R06C_ENABLE','1');monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','example:cloud')
    assert client.post(mpath+'/preview',json={'paths':['main.py']}).status_code==409
    assert client.post(mpath+'/preview',json={'paths':['main.py'],'endpoint':'https://outside.invalid'}).status_code==422


def test_real_loopback_http_stub_roundtrip(tmp_path,monkeypatch,enabled):
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append((self.path,data,self.headers.get('Authorization')))
            content=json.dumps(envelope(body)).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
        def log_message(self,*args): pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        monkeypatch.setattr(lm,'ENDPOINT',f'http://127.0.0.1:{server.server_port}/api/chat')
        pid,_,path,route,body,mpath,p=plan(tmp_path,monkeypatch)
        assert p['messages'][1]['content'] and not calls
        r=run(mpath,p);assert r.status_code==200,r.text
        data=r.json();assert data['receipt']['state']=='success' and data['draft']==body
        assert len(calls)==1 and calls[0][0]=='/api/chat' and calls[0][2] is None
        assert calls[0][1]['options']['num_predict']==lm.MAX_TOKENS and calls[0][1]['messages']==p['messages']
        assert client.get(path+'/workspace').json()['revisions']==[]
        assert run(mpath,p).status_code==409 and len(calls)==1
        assert client.post(route+'/preview',json=data['draft']).status_code==200
        row=client.get(mpath).json()['attempts'][0]; assert row['receipt']==data['receipt'] and 'messages' not in row
        with SessionLocal() as db:
            attempt=db.get(lm.ModelAttempt,p['id']);assert 'return 42' not in attempt.receipt and 'return 42' not in attempt.plan
            assert db.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid))==0
    finally: server.shutdown(); server.server_close();thread.join()


def test_confirm_config_expiry_and_cross_project(tmp_path,monkeypatch,enabled):
    pid,_,_,_,_,mpath,p=plan(tmp_path,monkeypatch)
    assert run(mpath,p,confirmed=False).status_code==409
    assert run(mpath,p,fingerprint='0'*64).status_code==409
    assert run(mpath.replace(f'/projects/{pid}/',f'/projects/{pid+100000}/'),p).status_code in (404,409)
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','different:7b')
    assert run(mpath,p).status_code==409
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')
    monkeypatch.setattr(lm,'now',lambda:p['plan']['expires_at'])
    assert run(mpath,p).status_code==409


def test_invalid_response_and_unknown_no_retry(tmp_path,monkeypatch,enabled):
    _,_,_,_,body,mpath,p=plan(tmp_path,monkeypatch)
    async def invalid(cfg,msg):
        bad={**body,'edits':[dict(body['edits'][0],path='other.py')]}
        return envelope(bad)
    monkeypatch.setattr(lm,'request_model',invalid)
    assert run(mpath,p).json()['receipt']['state']=='invalid'
    assert run(mpath,p).status_code==409
    p2=client.post(mpath+'/preview',json={'paths':['main.py']}).json()
    async def lost(cfg,msg): raise httpx.ReadTimeout('private detail')
    monkeypatch.setattr(lm,'request_model',lost)
    x=run(mpath,p2);assert x.json()['receipt']['state']=='unknown' and 'private detail' not in x.text
    assert run(mpath,p2).status_code==409


def test_revoked_task_during_model_call(tmp_path,monkeypatch,enabled):
    pid,issue,_,_,body,mpath,p=plan(tmp_path,monkeypatch)
    async def stale(cfg,msg):
        assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'复核撤回原有问题'}).status_code==200
        return envelope(body)
    monkeypatch.setattr(lm,'request_model',stale)
    x=run(mpath,p);assert x.status_code==200,x.text
    assert x.json()['receipt']['state']=='stale' and x.json()['draft'] is None


def test_budget_and_audit_tamper(tmp_path,monkeypatch,enabled):
    # Use the actual existing reserved count; set limit to exactly one remaining call.
    with SessionLocal() as db:
        count=db.scalar(select(func.count()).select_from(lm.ModelAttempt).where(lm.ModelAttempt.reserved_at>=lm.now()-86400))
    monkeypatch.setattr(lm,'MAX_DAILY',count+1)
    _,_,_,_,body,mpath,p=plan(tmp_path,monkeypatch)
    async def valid(cfg,msg):return envelope(body)
    monkeypatch.setattr(lm,'request_model',valid)
    assert run(mpath,p).json()['receipt']['state']=='success'
    p2=client.post(mpath+'/preview',json={'paths':['main.py']}).json()
    assert run(mpath,p2).status_code==409
    with SessionLocal() as db:
        row=db.get(lm.ModelAttempt,p['id']);row.state='pending';row.reserved_at=None;row.receipt=None;db.commit()
    assert client.get(mpath).status_code==409


def test_response_validation_and_original_gateway_unchanged(tmp_path,monkeypatch,enabled):
    import asyncio
    from app.model_gateway import complete
    pid,_,_,_,body,_,p=plan(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='inspection-only'):
        asyncio.run(complete(None,[],project_id=pid))
    for bad in [dict(envelope(body),done_reason='length'),dict(envelope(body),model='wrong:7b'),dict(envelope(body),eval_count=999999),dict(envelope(body),message={'role':'assistant','content':'{"x":1,"x":2}'})]:
        with pytest.raises(ValueError):lm.parse(bad,p['plan'])


def test_concurrent_reservation_one_winner(tmp_path,monkeypatch,enabled):
    from concurrent.futures import ThreadPoolExecutor
    _,_,_,_,body,mpath,p=plan(tmp_path,monkeypatch)
    entered=threading.Event(); release=threading.Event();calls=[]
    async def slow(cfg,msg):
        import asyncio
        calls.append(1);entered.set()
        await asyncio.to_thread(release.wait,5)
        return envelope(body)
    monkeypatch.setattr(lm,'request_model',slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f=pool.submit(run,mpath,p)
        try:
            assert entered.wait(5)
            assert pool.submit(run,mpath,p).result(timeout=5).status_code==409
        finally: release.set()
        assert f.result(timeout=5).json()['receipt']['state']=='success'
    assert calls==[1]


def test_transport_denies_redirect_and_oversize(tmp_path,monkeypatch,enabled):
    import asyncio
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']));calls.append(self.path)
            if self.path=='/redirect':
                self.send_response(302);self.send_header('Location','http://127.0.0.1:'+str(self.server.server_port)+'/target');self.end_headers()
            else:
                self.send_response(200);self.send_header('Content-Length',str(lm.MAX_HTTP+1));self.end_headers();self.wfile.write(b'x'*(lm.MAX_HTTP+1))
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        assert lm.ENDPOINT=='http://127.0.0.1:11434/api/chat'
        monkeypatch.setattr(lm,'ENDPOINT',f'http://127.0.0.1:{server.server_port}/redirect')
        with pytest.raises(httpx.HTTPStatusError):asyncio.run(lm.request_model(lm.config(),[]))
        assert calls==['/redirect']
        monkeypatch.setattr(lm,'ENDPOINT',f'http://127.0.0.1:{server.server_port}/big')
        with pytest.raises(ValueError,match='too large'):asyncio.run(lm.request_model(lm.config(),[]))
        assert calls==['/redirect','/big']
    finally:server.shutdown();server.server_close();thread.join()


def test_reservation_transaction_failure_no_http(tmp_path,monkeypatch,enabled):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from app.models import AuditLog
    _,_,_,_,body,mpath,p=plan(tmp_path,monkeypatch)
    calls=[]
    async def valid(cfg,msg):calls.append(1);return envelope(body)
    monkeypatch.setattr(lm,'request_model',valid)
    def fail(session,ctx):
        if any(isinstance(x,AuditLog) and x.action=='import.repair_model_reserved_r06c' for x in session.new):
            raise RuntimeError('injected reservation failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected reservation failure'):run(mpath,p)
    finally:event.remove(Session,'after_flush',fail)
    assert not calls
    assert client.get(mpath).json()['attempts'][0]['state']=='pending'
    assert run(mpath,p).json()['receipt']['state']=='success' and calls==[1]


def test_response_sensitive_content_rejected(tmp_path,monkeypatch,enabled):
    _,_,path,_,body,mpath,p=plan(tmp_path,monkeypatch)
    async def bad(cfg,msg):return envelope({**body,'edits':[dict(body['edits'][0],content='password = "sensitive1234"\n')]})
    monkeypatch.setattr(lm,'request_model',bad)
    r=run(mpath,p);assert r.status_code==200 and r.json()['receipt']['state']=='invalid'
    assert r.json()['draft'] is None and 'sensitive1234' not in r.text
    assert client.get(path+'/workspace').json()['revisions']==[]

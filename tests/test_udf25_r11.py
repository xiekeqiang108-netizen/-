import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from local_http import TestClient
from sqlalchemy import delete, func, select
from app.main import app
from app.db import SessionLocal
from app.udf25 import new_project_model as nm, local_repair_model as lm
from app.udf25.new_project_draft import NewProjectSnapshot
from test_v20 import client
from test_udf25_r10e import setup, draft, save

@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv('UDF_R11_ENABLE','1')
    monkeypatch.setenv('UDF_R06C_ENABLE','1')
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')


def preview(url,body):
    r=client.post(url+'/model/preview',json={'paths':body['paths']});assert r.status_code==200,r.text
    return r.json()


def run(url,p,**overrides):
    return client.post(url+'/model/'+p['id']+'/run',json={'fingerprint':p['fingerprint'],'confirmed':True,**overrides})


def envelope(body):
    return dict(model='test-local:7b',done=True,done_reason='stop',message={'role':'assistant','content':json.dumps(body)},prompt_eval_count=100,eval_count=80)


def test_model_roundtrip_real_loopback(monkeypatch,enabled,tmp_path):
    pid,i,url=setup();marker=tmp_path/'not-executed';body=draft(url,f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))));assert not self.headers.get('Authorization')
            raw=json.dumps(envelope(body)).encode();self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        monkeypatch.setattr(lm,'ENDPOINT',f'http://127.0.0.1:{server.server_port}/api/chat')
        p=preview(url,body);assert not calls
        r=run(url,p);assert r.status_code==200,r.text
        data=r.json();assert data['receipt']['state']=='success' and data['draft']=={**body,'model_attempt_id':p['id']}
        assert calls[0]['messages']==p['messages'] and calls[0]['options']['num_predict']==2048
        assert not client.get(url).json()['saved'] and not marker.exists()
        assert run(url,p).status_code==409 and len(calls)==1
        changed={**data['draft'],'files':[{'path':'main.py','content':'print(1)'}]+body['files'][1:]}
        assert client.post(url+'/preview',json=changed).status_code==409
        saved=save(url,data['draft']);assert saved['model_called'] and saved['source']=='local_model_unverified' and saved['revision']==data['receipt']['revision']
        assert client.get(url+'/download').status_code==200 and not marker.exists()
        # A historical receipt must remain valid even after the model is turned off.
        monkeypatch.delenv('UDF_R11_ENABLE');assert client.get(url+'/download').status_code==200
    finally:server.shutdown();server.server_close();thread.join()


def test_disabled_and_approval_binding(monkeypatch,enabled):
    pid,i,url=setup();body=draft(url)
    monkeypatch.delenv('UDF_R11_ENABLE');assert client.post(url+'/model/preview',json={'paths':body['paths']}).status_code==409
    monkeypatch.setenv('UDF_R11_ENABLE','1');p=preview(url,body)
    assert TestClient(app).post(url+'/model/preview',json={'paths':body['paths']}).status_code==401
    assert run(url,p,confirmed=False).status_code==409
    assert run(url,p,fingerprint='0'*64).status_code==409
    _,_,other=setup();assert run(other,p).status_code==404
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','other:7b');assert run(url,p).status_code==409
    monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b');monkeypatch.setattr(lm,'now',lambda:p['plan']['expires_at']);assert run(url,p).status_code==409


def test_invalid_or_timeout_consumes_attempt(monkeypatch,enabled):
    _,_,url=setup();body=draft(url);p=preview(url,body)
    async def invalid(cfg,msg):return envelope({**body,'files':[{'path':'main.py','content':'def :'}]+body['files'][1:]})
    monkeypatch.setattr(lm,'request_model',invalid);r=run(url,p);assert r.json()['receipt']['state']=='invalid' and r.json()['draft'] is None
    assert run(url,p).status_code==409
    p=preview(url,body)
    async def timeout(cfg,msg):raise httpx.ReadTimeout('private test detail')
    monkeypatch.setattr(lm,'request_model',timeout);r=run(url,p);assert r.json()['receipt']['state']=='unknown' and 'private test detail' not in r.text
    assert run(url,p).status_code==409


def test_new_requirement_during_call(monkeypatch,enabled):
    pid,i,url=setup();body=draft(url);p=preview(url,body)
    async def stale(cfg,msg):
        tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1';x=client.get(tpl).json();assert client.post(tpl,json={'fingerprint':x['fingerprint']}).status_code==200
        return envelope(body)
    monkeypatch.setattr(lm,'request_model',stale);r=run(url,p);assert r.json()['receipt']['state']=='stale' and r.json()['draft'] is None


def test_shared_budget_and_concurrent_reserve(monkeypatch,enabled):
    _,_,url=setup();body=draft(url);p=preview(url,body)
    with SessionLocal() as db:
        count=db.scalar(select(func.count()).select_from(nm.GenerationAttempt).where(nm.GenerationAttempt.reserved_at>=lm.now()-86400))
    # Existing repair budget is shared; set limit before preview because it is bound in config.
    monkeypatch.setattr(lm,'MAX_DAILY',count+1);p=preview(url,body)
    calls=[]
    async def valid(cfg,msg):calls.append(1);return envelope(body)
    monkeypatch.setattr(lm,'request_model',valid)
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(lambda _:run(url,p).status_code,range(2)))
    assert sorted(results)==[200,409] and calls==[1]
    with SessionLocal() as db:
        with pytest.raises(ValueError,match='额度'):nm.shared_budget(db,lm.now())
    assert client.post(url+'/model/preview',json={'paths':body['paths']}).status_code==409


def test_receipt_history_tamper(monkeypatch,enabled):
    pid,i,url=setup();body=draft(url);p=preview(url,body)
    async def valid(cfg,msg):return envelope(body)
    monkeypatch.setattr(lm,'request_model',valid);d=run(url,p).json()['draft'];save(url,d)
    with SessionLocal() as db:
        row=db.get(nm.GenerationAttempt,p['id']);row.receipt=row.receipt.replace('test-local:7b','wrong:7b');db.commit()
    assert client.get(url+'/download').status_code==409
    # Restore the test-only row so subsequent shared budget tests are independent.
    with SessionLocal() as db:
        row=db.get(nm.GenerationAttempt,p['id']);row.receipt=row.receipt.replace('wrong:7b','test-local:7b');db.commit()


def test_deleted_history_blocks_budget(monkeypatch,enabled):
    _,_,url=setup();body=draft(url);p=preview(url,body)
    with SessionLocal() as db:
        row=db.get(nm.GenerationAttempt,p['id']);backup={c.name:getattr(row,c.name) for c in row.__table__.columns};db.delete(row);db.commit()
    assert client.post(url+'/model/preview',json={'paths':body['paths']}).status_code==409
    with SessionLocal() as db:db.add(nm.GenerationAttempt(**backup));db.commit()


def test_shared_budget_with_repair_record(monkeypatch,enabled,tmp_path):
    from test_udf25_r06c import plan as repair_plan,run as repair_run,envelope as repair_envelope
    _,_,_,_,repair_body,mpath,p=repair_plan(tmp_path,monkeypatch)
    async def valid(cfg,msg):return repair_envelope(repair_body)
    monkeypatch.setattr(lm,'request_model',valid)
    assert repair_run(mpath,p).json()['receipt']['state']=='success'
    with SessionLocal() as db:
        total=sum(db.scalar(select(func.count()).select_from(cls).where(cls.reserved_at>=lm.now()-86400)) for cls in (nm.GenerationAttempt,lm.ModelAttempt))
    monkeypatch.setattr(lm,'MAX_DAILY',total)
    _,_,url=setup();body=draft(url)
    assert client.post(url+'/model/preview',json={'paths':body['paths']}).status_code==409


def test_history_and_reservation_tamper(monkeypatch,enabled):
    _,_,url=setup();body=draft(url);p=preview(url,body)
    async def valid(cfg,msg):return envelope(body)
    monkeypatch.setattr(lm,'request_model',valid);result=run(url,p).json()
    history=client.get(url+'/model').json()['attempts'];assert history==[{'id':p['id'],'state':'success','receipt':result['receipt']}]
    assert 'draft' not in history[0]
    with SessionLocal() as db:
        row=db.get(nm.GenerationAttempt,p['id']);original=row.reserved_at;row.reserved_at-=10;db.commit()
    _,_,other=setup();body2=draft(other)
    assert client.post(other+'/model/preview',json={'paths':body2['paths']}).status_code==409
    with SessionLocal() as db:
        row=db.get(nm.GenerationAttempt,p['id']);row.reserved_at=original;db.commit()

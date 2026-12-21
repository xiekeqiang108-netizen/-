import asyncio
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
import httpx
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import Project, AIProfile, AuditLog
from app.budget import BudgetReservation
from app.udf25 import model_center as m
from app import model_gateway as gateway
from sqlalchemy import select,func

client=TestClient(app,headers={'Authorization':'Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=='})
BASE='/api/r10b/models'

@pytest.fixture
def setup(monkeypatch):
    name=secrets.token_hex(8)
    with SessionLocal() as db:
        p=Project(name=name,slug=name);a=AIProfile(name=name,base_url='https://example.invalid/v1',model='test-model',api_key_env='R10B_TEST_KEY')
        db.add_all([p,a]);db.commit();pid=p.id;aid=a.id
    monkeypatch.setenv('R10B_TEST_KEY','test-secret-not-for-output-123456')
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1')
    monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS',json.dumps({'R10B_TEST_KEY':'https://example.invalid/v1'}))
    monkeypatch.setenv('UDF_CLOUD_ENDPOINTS',json.dumps(['https://example.invalid/v1']))
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS',json.dumps({str(pid):[dict(profile_id=aid,endpoint='https://example.invalid/v1',model='test-model',credential='R10B_TEST_KEY',cloud=True)]}))
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps({'daily':100,'monthly':100,'projects':{str(pid):100},'prices':{str(aid):{'endpoint':'https://example.invalid/v1','model':'test-model','input':1,'output':2}}}))
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','1000');monkeypatch.setenv('UDF_MONTHLY_CLOUD_CALLS','1000')
    return pid,aid,f'{BASE}/projects/{pid}/profiles/{aid}/probe'


def preview(path):
    r=client.post(path+'-preview');assert r.status_code==200,r.text;return r.json()


def run(path,x,**body):
    return client.post(path+'/'+x['id'],json={'confirmed':True,'fingerprint':x['fingerprint'],**body})


def test_owner_boundary_and_readonly(setup,monkeypatch):
    pid,aid,path=setup
    assert TestClient(app).get(BASE).status_code==401
    assert client.get(BASE+'?project_id=99999999').status_code==404
    async def fail(*args,**kw): raise AssertionError('network not allowed')
    monkeypatch.setattr(m,'complete',fail);monkeypatch.setattr(m,'tags',fail)
    r=client.get(BASE+f'?project_id={pid}');assert r.status_code==200
    item=next(x for x in r.json()['profiles'] if x['profile_id']==aid)
    assert item['synthetic_probe_eligible'] and item['estimate_usd']>0
    assert 'test-secret' not in r.text and 'R10B_TEST_KEY' not in r.text and not r.json()['network_checked']
    assert not r.json()['imported_cloud_allowed']


def test_probe_actual_gateway_with_transport_substitute(setup,monkeypatch):
    pid,aid,path=setup;seen=[]
    class Client:
        def __init__(self,**kwargs): assert kwargs['trust_env'] is False and kwargs['follow_redirects'] is False
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def post(self,url,**kwargs):
            seen.append((url,kwargs))
            return httpx.Response(200,request=httpx.Request('POST',url),json={'choices':[{'message':{'content':'provider reply not exposed'}}],'usage':{'prompt_tokens':3,'completion_tokens':4}})
    monkeypatch.setattr(gateway.httpx,'AsyncClient',Client)
    x=preview(path);assert x['message']=='Reply with OK.' and not x['source_sent'] and not seen
    with SessionLocal() as db: before=db.scalar(select(func.count()).select_from(BudgetReservation).where(BudgetReservation.project_id==pid))
    assert run(path,x,confirmed=False).status_code==409
    r=run(path,x);assert r.status_code==200,r.text;assert r.json()['state']=='response_received' and 'provider reply' not in r.text
    assert len(seen)==1 and seen[0][1]['json']['messages']==m.synthetic_messages() and seen[0][1]['json']['max_tokens']==10
    assert run(path,x).status_code==409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(BudgetReservation).where(BudgetReservation.project_id==pid))==before+1
        assert db.get(m.CloudProbe,x['id']).state=='response_received'


@pytest.mark.parametrize('change',['cloud_off','binding','price','project','expired','audit'])
def test_preview_revoked(setup,monkeypatch,change):
    pid,aid,path=setup;x=preview(path)
    async def fail(*args,**kw):raise AssertionError('must not send')
    monkeypatch.setattr(m,'complete',fail)
    if change=='cloud_off':monkeypatch.setenv('UDF_ALLOW_CLOUD','0')
    if change=='binding':monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS','{}')
    if change=='price':monkeypatch.setenv('UDF_USD_BUDGET','{}')
    if change=='project':
        with SessionLocal() as db: db.get(Project,pid).status='import_review';db.commit()
    if change=='expired':
        t=m.time.time();monkeypatch.setattr(m.time,'time',lambda:t+301)
    if change=='audit':
        with SessionLocal() as db:
            a=db.scalar(select(AuditLog).where(AuditLog.detail==x['fingerprint']));db.delete(a);db.commit()
    assert run(path,x).status_code==409


def test_cross_project_and_failure_consumed(setup,monkeypatch):
    pid,aid,path=setup;x=preview(path)
    async def failure(*args,**kw):raise RuntimeError('secret transport details')
    monkeypatch.setattr(m,'complete',failure)
    assert run(path.replace(f'projects/{pid}/',f'projects/{pid+999999}/'),x).status_code==404
    r=run(path,x);assert r.status_code==200 and r.json()['state']=='failed_or_unknown' and 'secret transport' not in r.text
    assert run(path,x).status_code==409


def test_local_http_metadata_only(monkeypatch):
    paths=[]
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path);self.send_response(200);self.end_headers();self.wfile.write(b'{"models":[{"name":"test:7b"},{"name":"untrusted secret label"}]}')
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    monkeypatch.setattr(m,'TAGS_URL',f'http://127.0.0.1:{server.server_port}/api/tags')
    monkeypatch.setenv('UDF_R06C_ENABLE','1');monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test:7b')
    try:
        assert client.post(BASE+'/local-check',json={'confirmed':False}).status_code==409 and not paths
        r=client.post(BASE+'/local-check',json={'confirmed':True});assert r.status_code==200,r.text
        assert r.json()['reachable'] and r.json()['configured_model_present'] and not r.json()['inference_verified']
        assert 'untrusted secret label' not in r.text and paths==['/api/tags']
    finally:server.shutdown();server.server_close();thread.join()


@pytest.mark.parametrize('mode',['redirect','too_large','compressed','invalid'])
def test_local_transport_limits(monkeypatch,mode):
    def handler(req):
        assert req.method=='GET' and str(req.url)==m.TAGS_URL
        if mode=='redirect':return httpx.Response(302,headers={'Location':'https://example.invalid'})
        if mode=='too_large':return httpx.Response(200,stream=httpx.ByteStream(b'x'*(m.MAX_TAGS_BYTES+1)))
        if mode=='compressed':return httpx.Response(200,headers={'Content-Encoding':'gzip'},content=b'')
        return httpx.Response(200,stream=httpx.ByteStream(b'{"models":null}'))
    original=httpx.AsyncClient
    def factory(**kwargs):
        assert not kwargs['trust_env'] and not kwargs['follow_redirects']
        return original(transport=httpx.MockTransport(handler),**kwargs)
    monkeypatch.setattr(m.httpx,'AsyncClient',factory)
    r=client.post(BASE+'/local-check',json={'confirmed':True})
    assert r.status_code==200 and r.json()['reachable'] is False


def test_source_grant_blocks_cloud(setup):
    from app.code_context import SourceGrant
    pid,aid,path=setup
    with SessionLocal() as db:
        db.add(SourceGrant(project_id=pid,files='[]',fingerprint='a'*64));db.commit()
    r=client.get(BASE+f'?project_id={pid}')
    assert 'source_project_local_only' in next(x for x in r.json()['profiles'] if x['profile_id']==aid)['blockers']
    assert client.post(path+'-preview').status_code==409


def test_profile_change_invalidates_preview(setup):
    pid,aid,path=setup;x=preview(path)
    with SessionLocal() as db: db.get(AIProfile,aid).model='another-model';db.commit()
    assert run(path,x).status_code==409


def test_concurrent_approval(setup,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    pid,aid,path=setup;x=preview(path);seen=[]
    async def fake(*args,**kw):
        seen.append(1);await asyncio.sleep(.15);return 'OK'
    monkeypatch.setattr(m,'complete',fake)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b=pool.submit(run,path,x),pool.submit(run,path,x)
        assert sorted([a.result().status_code,b.result().status_code])==[200,409]
    assert seen==[1]


def test_budget_and_key_missing(setup,monkeypatch):
    pid,aid,path=setup
    monkeypatch.delenv('R10B_TEST_KEY');monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','0')
    item=next(x for x in client.get(BASE+f'?project_id={pid}').json()['profiles'] if x['profile_id']==aid)
    assert {'credential_missing','daily_call_limit'}<=set(item['blockers'])
    assert client.post(path+'-preview').status_code==409

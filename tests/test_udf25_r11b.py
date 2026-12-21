import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.db import SessionLocal
from app.udf25 import modular_generation as mg, local_repair_model as lm
from test_udf25_r10e import setup, save, draft
from test_udf25_r11 import enabled, envelope
from test_v20 import client


def plan():
    return {'modules':[
        {'id':'core','purpose':'Business core','interface':'core.total(x) returns x+1','depends_on':[],'paths':['core.py']},
        {'id':'entry','purpose':'Entry and docs','interface':'main imports core.total','depends_on':['core'],'paths':['main.py','README.md','requirements.txt']}]}


def freeze(url,body=None):
    body=body or plan();r=client.post(url+'/modules/plan/preview',json=body);assert r.status_code==200,r.text
    r=client.post(url+'/modules/plan/freeze',json={**body,'fingerprint':r.json()['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    return r.json()


def preview(url,mid):
    r=client.post(url+'/modules/batch/preview',json={'module_id':mid});assert r.status_code==200,r.text
    return r.json()


def run(url,p,**extra):
    return client.post(url+'/modules/batch/'+p['id']+'/run',json={'confirmed':True,'fingerprint':p['fingerprint'],**extra})


def answer(p,files=None):
    content={'core.py':'def total(x):\n    return x+1\n','main.py':'from core import total\nprint(total(2))\n','README.md':'Run python main.py after review.','requirements.txt':''}
    return envelope({'context_fingerprint':p['plan']['context_fingerprint'],'files':files if files is not None else [{'path':path,'content':content[path]} for path in p['plan']['paths']]})


def complete(url,mid,monkeypatch):
    p=preview(url,mid)
    async def fake(cfg,msg):
        assert msg==p['messages'];return answer(p)
    monkeypatch.setattr(lm,'request_model',fake);r=run(url,p);assert r.status_code==200,r.text
    assert r.json()['receipt']['state']=='success';return p


def test_roundtrip_persist_merge(monkeypatch,enabled):
    _,_,url=setup();f=freeze(url)
    assert client.get(url+'/modules/assemble').status_code==409
    assert client.post(url+'/modules/batch/preview',json={'module_id':'entry'}).status_code==409
    p=complete(url,'core',monkeypatch)
    assert run(url,p).status_code==409
    status=client.get(url+'/modules').json();assert [m['state'] for m in status['modules']]==['complete','ready']
    with SessionLocal() as db: assert db.get(mg.BatchArtifact,p['id']) is not None
    p2=complete(url,'entry',monkeypatch)
    assert p2['plan']['dependency_revisions']=={'core':status['modules'][0]['revision']}
    assert 'return x+1' not in json.dumps(p2['messages'])
    data=client.get(url+'/modules/assemble').json();d=data['draft'];assert d['modular_plan']==f['fingerprint']
    changed={**d,'files':[{**x,'content':'print(5)'} if x['path']=='main.py' else x for x in d['files']]}
    assert client.post(url+'/preview',json=changed).status_code==409
    assert client.post(url+'/preview',json={**d,'modular_plan':None}).status_code==409
    record=save(url,d);assert record['source']=='modular_local_model_unverified' and record['revision']==data['revision']
    monkeypatch.delenv('UDF_R11_ENABLE');r=client.get(url+'/download');assert r.status_code==200,r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z: assert set(z.namelist())==set(d['paths']) and z.read('core.py')==b'def total(x):\n    return x+1\n'


def test_bad_plan_and_approval(enabled):
    _,_,url=setup()
    for change in ('cycle','duplicate','path','missing'):
        b=plan()
        if change=='cycle':b['modules'][0]['depends_on']=['entry']
        if change=='duplicate':b['modules'][1]['id']='core'
        if change=='path':b['modules'][1]['paths'].append('Core.py')
        if change=='missing':b['modules'][1]['paths'].remove('README.md')
        assert client.post(url+'/modules/plan/preview',json=b).status_code==409
    b=plan();p=client.post(url+'/modules/plan/preview',json=b).json()
    assert client.post(url+'/modules/plan/freeze',json={**b,'fingerprint':p['fingerprint'],'confirmed':False}).status_code==409
    freeze(url,b);assert client.post(url+'/modules/plan/preview',json=b).status_code==409
    assert client.post(url+'/model/preview',json={'paths':['main.py','README.md','requirements.txt']}).status_code==409


def test_invalid_retry_and_route_separation(monkeypatch,enabled):
    _,_,url=setup();freeze(url);p=preview(url,'core')
    assert client.post(url+'/model/'+p['id']+'/run',json={'confirmed':True,'fingerprint':p['fingerprint']}).status_code==409
    async def invalid(cfg,msg):return answer(p,[{'path':'other.py','content':'print(1)'}])
    monkeypatch.setattr(lm,'request_model',invalid);r=run(url,p);assert r.json()['receipt']['state']=='invalid'
    assert not r.json()['persisted'];complete(url,'core',monkeypatch)


def test_concurrent_and_cross_project(monkeypatch,enabled):
    _,_,url=setup();freeze(url);p=preview(url,'core');_,_,other=setup();freeze(other)
    assert run(other,p).status_code==404
    calls=[]
    async def valid(cfg,msg):calls.append(1);return answer(p)
    monkeypatch.setattr(lm,'request_model',valid)
    with ThreadPoolExecutor(2) as pool: results=list(pool.map(lambda _:run(url,p).status_code,range(2)))
    assert sorted(results)==[200,409] and calls==[1]


def test_artifact_tamper_and_missing(monkeypatch,enabled):
    _,_,url=setup();freeze(url);p=complete(url,'core',monkeypatch)
    with SessionLocal() as db:
        row=db.get(mg.BatchArtifact,p['id']);original=row.artifact;row.artifact=original.replace('x+1','x+2');db.commit()
    assert client.get(url+'/modules').status_code==409
    with SessionLocal() as db:
        row=db.get(mg.BatchArtifact,p['id']);db.delete(row);db.commit()
    assert client.post(url+'/modules/batch/preview',json={'module_id':'entry'}).status_code==409
    with SessionLocal() as db:db.add(mg.BatchArtifact(attempt_id=p['id'],artifact=original));db.commit()


def test_requirement_change_and_disabled(monkeypatch,enabled):
    pid,i,url=setup();freeze(url);p=preview(url,'core')
    monkeypatch.delenv('UDF_R11_ENABLE');assert run(url,p).status_code==409
    monkeypatch.setenv('UDF_R11_ENABLE','1')
    tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1';x=client.get(tpl).json();assert client.post(tpl,json={'fingerprint':x['fingerprint']}).status_code==200
    assert run(url,p).status_code==409 and client.get(url+'/modules').status_code==409


def test_no_execution_and_saved_tamper(monkeypatch,enabled,tmp_path):
    _,_,url=setup();freeze(url);p=preview(url,'core');marker=tmp_path/'not-executed'
    async def fake(cfg,msg):return answer(p,[{'path':'core.py','content':f'from pathlib import Path\nPath({str(marker)!r}).touch()\n'}])
    monkeypatch.setattr(lm,'request_model',fake);assert run(url,p).json()['persisted'];complete(url,'entry',monkeypatch)
    save(url,client.get(url+'/modules/assemble').json()['draft']);assert not marker.exists()
    with SessionLocal() as db:
        row=db.get(mg.BatchArtifact,p['id']);row.artifact='{}';db.commit()
    assert client.get(url+'/download').status_code==409 and not marker.exists()


def test_model_architecture_proposal_and_freeze(monkeypatch,enabled):
    _,_,url=setup();p=client.post(url+'/modules/architecture/preview').json()
    async def fake(cfg,msg):
        assert msg==p['messages'];return envelope({'context_fingerprint':p['plan']['context_fingerprint'],**plan()})
    monkeypatch.setattr(lm,'request_model',fake)
    assert run(url,p).status_code==409
    r=client.post(url+'/modules/architecture/'+p['id']+'/run',json={'confirmed':True,'fingerprint':p['fingerprint']});assert r.status_code==200,r.text
    assert r.json()['receipt']['state']=='success' and not r.json()['frozen']
    proposal=r.json()['proposal'];assert client.get(url+'/modules/architecture/'+p['id']).json()['proposal']==proposal
    assert client.get(url+'/modules').json()['plan'] is None
    modified=json.loads(json.dumps(proposal));modified['modules'][0]['interface']='different'
    assert client.post(url+'/modules/plan/preview',json=modified).status_code==409
    f=freeze(url,proposal);assert f['plan']['architecture_attempt_id']==p['id']
    complete(url,'core',monkeypatch);complete(url,'entry',monkeypatch)
    saved=save(url,client.get(url+'/modules/assemble').json()['draft']);assert saved['source']=='modular_local_model_unverified'
    with SessionLocal() as db:
        row=db.get(mg.BatchArtifact,p['id']);row.artifact='{}';db.commit()
    assert client.get(url+'/download').status_code==409


def test_invalid_architecture_and_shared_attempt_limit(monkeypatch,enabled):
    _,_,url=setup();p=client.post(url+'/modules/architecture/preview').json();bad=plan();bad['modules'][0]['depends_on']=['entry']
    async def fake(cfg,msg):return envelope({'context_fingerprint':p['plan']['context_fingerprint'],**bad})
    monkeypatch.setattr(lm,'request_model',fake)
    r=client.post(url+'/modules/architecture/'+p['id']+'/run',json={'confirmed':True,'fingerprint':p['fingerprint']});assert r.json()['receipt']['state']=='invalid'
    assert client.get(url+'/modules/architecture/'+p['id']).status_code==409
    assert client.post(url+'/modules/architecture/'+p['id']+'/run',json={'confirmed':True,'fingerprint':p['fingerprint']}).status_code==409
    freeze(url);assert client.get(url+'/modules').json()['attempts_used']==1


def test_loopback_architecture_and_two_batches(monkeypatch,enabled):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    _,_,url=setup();requests=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(body)
            ctx=json.loads(body['messages'][1]['content']);fp=ctx['context_fingerprint'];payload=ctx['context']
            if payload['protocol']==mg.ARCH: result={'context_fingerprint':fp,**plan()}
            else:
                texts={'core.py':'def total(x):\n    return x+1\n','main.py':'from core import total\nprint(total(2))\n','README.md':'Review before manual run.','requirements.txt':''}
                result={'context_fingerprint':fp,'files':[{'path':path,'content':texts[path]} for path in payload['module']['paths']]}
            raw=json.dumps(envelope(result)).encode();self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        monkeypatch.setattr(lm,'ENDPOINT',f'http://127.0.0.1:{server.server_port}/api/chat')
        p=client.post(url+'/modules/architecture/preview').json();assert not requests
        r=client.post(url+'/modules/architecture/'+p['id']+'/run',json={'fingerprint':p['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
        freeze(url,r.json()['proposal'])
        for mid in ['core','entry']:
            p=preview(url,mid);r=run(url,p);assert r.status_code==200,r.text;assert r.json()['persisted']
        d=client.get(url+'/modules/assemble').json()['draft'];save(url,d)
        assert len(requests)==3 and all(r['options']['num_predict']==2048 for r in requests)
        assert client.get(url+'/download').status_code==200
    finally:server.shutdown();server.server_close();thread.join()


def test_batch_unknown_retry_and_budget(monkeypatch,enabled):
    import httpx
    from sqlalchemy import select,func
    from app.udf25 import new_project_model as nm
    _,_,url=setup();freeze(url);p=preview(url,'core')
    async def timeout(cfg,msg):raise httpx.ReadTimeout('private diagnostic')
    monkeypatch.setattr(lm,'request_model',timeout);r=run(url,p);assert r.json()['receipt']['state']=='unknown' and 'private diagnostic' not in r.text
    assert client.get(url+'/modules').json()['attempts_used']==1
    assert run(url,p).status_code==409
    with SessionLocal() as db:
        count=sum(db.scalar(select(func.count()).select_from(cls).where(cls.reserved_at>=lm.now()-86400)) for cls in (nm.GenerationAttempt,lm.ModelAttempt))
    monkeypatch.setattr(lm,'MAX_DAILY',count)
    assert client.post(url+'/modules/batch/preview',json={'module_id':'core'}).status_code==409

import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from local_http import TestClient
from sqlalchemy import select, delete
from app.main import app
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25.new_project_draft import NewProjectSnapshot, ACTION
from test_v20 import client
from test_udf25_r10d import new_project
from test_project_import import upload, archive


def setup():
    pid=new_project()
    tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1'
    r=client.get(tpl).json()
    i=client.post(tpl,json={'fingerprint':r['fingerprint']}).json()
    decision=f'/api/v33/projects/{pid}/interviews/{i["id"]}/decision'
    url=f'/api/v91/projects/{pid}/new-project-draft/{i["id"]}'
    assert client.get(url).status_code==409
    assert client.post(decision,json={'approved':True,'fingerprint':i['fingerprint']}).status_code==200
    return pid,i,url


def draft(url, main='print("synthetic example")\n'):
    files=[{'path':'main.py','content':main},{'path':'README.md','content':'Run with python main.py; review first.'},{'path':'requirements.txt','content':''},{'path':'tests/test_main.py','content':'def test_synthetic():\n    assert True\n'}]
    paths=[f['path'] for f in files]
    r=client.post(url+'/context',json={'paths':paths}); assert r.status_code==200,r.text
    assert not r.json()['model_called']
    return {'paths':paths,'context_fingerprint':r.json()['context_fingerprint'],'files':files}


def save(url,body):
    p=client.post(url+'/preview',json=body); assert p.status_code==200,p.text
    r=client.post(url+'/save',json={**body,'approval':p.json()['approval'],'confirmed':True}); assert r.status_code==200,r.text
    return r.json()


def test_new_project_draft_roundtrip(tmp_path):
    pid,i,url=setup()
    # Syntax-valid code that would mutate a marker if executed. Never run it.
    marker=tmp_path/'must-not-exist'
    body=draft(url,f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
    preview=client.post(url+'/preview',json=body).json()
    assert not preview['saved'] and not preview['execution_allowed'] and not preview['delivery_allowed']
    assert client.get(url+'/download').status_code==404
    assert client.post(url+'/save',json={**body,'approval':preview['approval'],'confirmed':False}).status_code==409
    r=save(url,body); assert r['saved'] and not r['production_ready'] and not marker.exists()
    blob=client.get(url+'/download'); assert blob.status_code==200
    with zipfile.ZipFile(io.BytesIO(blob.content)) as z:
        assert set(z.namelist())==set(body['paths'])
        assert z.read('main.py').decode()==body['files'][0]['content']
    assert not marker.exists() and client.get(url).json()['saved']
    assert client.post(url+'/save',json={**body,'approval':r['approval'],'confirmed':True}).status_code==409


def test_path_and_content_guards():
    _,_,url=setup(); body=draft(url)
    for bad in ['../x.py','CON.py','dir\\x.py','data/x.py','.env','x.bat','Main.py','x.py/a.py']:
        paths=body['paths']+[bad]
        if bad=='x.py/a.py': paths+=['x.py']
        assert client.post(url+'/context',json={'paths':paths}).status_code==409,bad
    for bad in ['def :', 'token="'+('sk-'+'x'*30)+'"', '\x00']:
        changed={**body,'files':[{'path':'main.py','content':bad}]+body['files'][1:]}
        assert client.post(url+'/preview',json=changed).status_code==409
    assert client.post(url+'/preview',json={**body,'files':body['files'][:-1]}).status_code==409
    assert client.post(url+'/preview',json={**body,'files':body['files']+[body['files'][0]]}).status_code==409


def test_stale_approval_and_requirement():
    pid,i,url=setup(); body=draft(url)
    p=client.post(url+'/preview',json=body).json()
    modified={**body,'files':[{'path':'main.py','content':'print(2)'}]+body['files'][1:]}
    assert client.post(url+'/save',json={**modified,'approval':p['approval'],'confirmed':True}).status_code==409
    tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1'
    x=client.get(tpl).json(); assert client.post(tpl,json={'fingerprint':x['fingerprint']}).status_code==200
    assert client.post(url+'/save',json={**body,'approval':p['approval'],'confirmed':True}).status_code==409


def test_auth_and_import_boundary():
    pid,i,url=setup(); body=draft(url)
    assert TestClient(app).get(url).status_code==401
    other=new_project(); assert client.get(url.replace(f'/{pid}/',f'/{other}/')).status_code==404
    slug='r10e-import-'+uuid4().hex[:10]; raw=archive([('main.py','print(1)')])
    pre=upload('import-preview',raw,slug); assert pre.status_code==200,pre.text
    r=upload('register',raw,slug,pre.json()['approval_fingerprint']); assert r.status_code==200,r.text
    imported=r.json()['project_id']
    assert client.post(url.replace(f'/{pid}/',f'/{imported}/')+'/context',json={'paths':body['paths']}).status_code==409


def test_concurrent_save_and_tamper():
    pid,i,url=setup(); body=draft(url); p=client.post(url+'/preview',json=body).json()
    args={**body,'approval':p['approval'],'confirmed':True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:client.post(url+'/save',json=args).status_code,range(2)))
    assert sorted(results)==[200,409]
    with SessionLocal() as db:
        row=db.get(NewProjectSnapshot,(pid,i['id'])); row.snapshot=b'bad'; db.commit()
    assert client.get(url+'/download').status_code==409


def test_history_deletion_cannot_reset():
    pid,i,url=setup(); body=draft(url); save(url,body)
    with SessionLocal() as db:
        db.execute(delete(NewProjectSnapshot).where(NewProjectSnapshot.project_id==pid,NewProjectSnapshot.interview_id==i['id'])); db.commit()
    assert client.get(url).status_code==409
    assert client.post(url+'/context',json={'paths':body['paths']}).status_code==409


def test_audit_failure_rolls_back(monkeypatch):
    pid,i,url=setup(); body=draft(url); p=client.post(url+'/preview',json=body).json()
    from sqlalchemy.orm import Session
    original=Session.commit
    def fail(self):
        if any(isinstance(o,NewProjectSnapshot) for o in self.new): raise RuntimeError('test failure')
        return original(self)
    monkeypatch.setattr(Session,'commit',fail)
    quiet=TestClient(app,headers=client.headers,raise_server_exceptions=False)
    assert quiet.post(url+'/save',json={**body,'approval':p['approval'],'confirmed':True}).status_code==500
    with SessionLocal() as db:
        assert db.get(NewProjectSnapshot,(pid,i['id'])) is None
        assert not db.scalars(select(AuditLog).where(AuditLog.action==ACTION,AuditLog.target==f'{pid}:{i["id"]}')).all()

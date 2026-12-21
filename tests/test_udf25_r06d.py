import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
from local_http import TestClient
from sqlalchemy import event,select
from sqlalchemy.orm import Session
from app.main import app
from app.db import SessionLocal
from app.project_import import read_baseline
from app.udf25.iteration import IterationChain
from app.udf25.primary_workspace import PrimarySnapshot
from test_udf25_workspace_api import task,isolated_workspace
from test_import_issue_review import approve
from test_v20 import client


def setup_chain(tmp_path,monkeypatch):
    isolated_workspace(tmp_path,monkeypatch)
    pid,issue,path=task()
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        z.writestr('main.py','def run():\n    return 1\n')
        z.writestr('other.py','kept = 7\n')
    raw=out.getvalue();p=client.post(path+'/workspace/preview',content=raw,headers={'Content-Type':'application/zip'});assert p.status_code==200,p.text
    r=client.post(path+'/workspace',content=raw,headers={'Content-Type':'application/zip','X-UDF-Approval':p.json()['approval']});assert r.status_code==200,r.text
    return pid,issue,path,path+'/repair-iteration',r.json()['revision']


def draft(route,parent,value):
    r=client.post(route+'/context',json={'parent_revision':parent,'paths':['main.py']});assert r.status_code==200,r.text
    x=r.json();f=x['context']['files'][0]
    return dict(parent_revision=parent,paths=['main.py'],context_fingerprint=x['context_fingerprint'],diagnosis='待验证的迭代改进',edits=[dict(path='main.py',before_sha256=f['before_sha256'],content=f'def run():\n    return {value}\n')])


def preview(route,body):
    r=client.post(route+'/preview',json=body);assert r.status_code==200,r.text
    return r.json()


def save(route,body,p):
    return client.post(route+'/save',json={**body,'approval':p['approval'],'confirmed':True})


def test_two_iterations_preserve_all_versions(tmp_path,monkeypatch):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    original=read_baseline(pid)[1]
    a=draft(route,root,2);p=preview(route,a);assert save(route,a,p).status_code==200
    b=draft(route,p['revision'],3);q=preview(route,b);assert 'return 2' in q['changes']['main.py'];assert save(route,b,q).status_code==200
    history=client.get(route).json();assert history['head']==q['revision'];assert [x['parent'] for x in history['history']]==[root,p['revision']]
    for rev,num in [(root,1),(p['revision'],2),(q['revision'],3)]:
        r=client.get(path+'/workspace/'+rev);assert r.status_code==200
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            assert z.read('other.py')==b'kept = 7\n';assert f'return {num}'.encode() in z.read('main.py')
    assert read_baseline(pid)[1]==original
    assert q['impact']['changed']==['main.py'] and 'other.py' in q['original_impact']['changed']


def test_stale_and_concurrent_parent(tmp_path,monkeypatch):
    _,_,_,route,root=setup_chain(tmp_path,monkeypatch)
    a=draft(route,root,2);b=draft(route,root,3);p=preview(route,a);q=preview(route,b)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda pair:save(route,*pair).status_code,[(a,p),(b,q)]))
    assert sorted(results)==[200,409]
    assert client.post(route+'/context',json={'parent_revision':root,'paths':['main.py']}).status_code==409
    assert len(client.get(route).json()['history'])==1


def test_scope_and_review_invalidation(tmp_path,monkeypatch):
    pid,issue,_,route,root=setup_chain(tmp_path,monkeypatch)
    body=draft(route,root,2);p=preview(route,body)
    assert TestClient(app).get(route).status_code==401
    assert client.post(route+'/preview',json={**body,'parent_revision':'0'*64}).status_code==409
    assert client.post(route+'/preview',json={**body,'edits':[{'path':'other.py','before_sha256':body['edits'][0]['before_sha256'],'content':'pass'}]}).status_code==409
    assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'复核撤销确认'}).status_code==200
    assert save(route,body,p).status_code==409


def test_history_tampering_and_missing_head(tmp_path,monkeypatch):
    pid,issue,_,route,root=setup_chain(tmp_path,monkeypatch)
    b=draft(route,root,2);p=preview(route,b);assert save(route,b,p).status_code==200
    with SessionLocal() as db:
        row=db.get(IterationChain,(pid,issue,p['binding']));row.history='[]';db.commit()
    assert client.get(route).status_code==409
    with SessionLocal() as db:
        db.delete(db.get(IterationChain,(pid,issue,p['binding'])));db.commit()
    assert client.get(route).status_code==409


def test_transaction_rollback_and_retry(tmp_path,monkeypatch):
    import pytest
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    b=draft(route,root,2);p=preview(route,b)
    def fail(session,ctx):
        if any(isinstance(x,IterationChain) for x in session.new): raise RuntimeError('injected iteration failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected iteration failure'): save(route,b,p)
    finally: event.remove(Session,'after_flush',fail)
    assert client.get(route).json()['history']==[]
    assert len(client.get(path+'/workspace').json()['revisions'])==1
    assert save(route,b,p).status_code==200


def test_snapshot_tamper_and_cross_project(tmp_path,monkeypatch):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    b=draft(route,root,2);p=preview(route,b);assert save(route,b,p).status_code==200
    other,_,_,other_route,other_root=setup_chain(tmp_path,monkeypatch)
    assert client.post(other_route+'/preview',json=b).status_code==409
    with SessionLocal() as db:
        db.get(PrimarySnapshot,(pid,issue,p['binding'],p['revision'])).snapshot=b'bad';db.commit()
    assert client.get(route).status_code==409

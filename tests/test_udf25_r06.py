import copy
from local_http import TestClient
from sqlalchemy import select, func, event
from sqlalchemy.orm import Session
from app.main import app
from app.db import SessionLocal
from app.udf25.primary_workspace import PrimarySnapshot
from app.project_import import read_baseline
from test_udf25_workspace_api import task, isolated_workspace
from test_import_issue_review import approve
from test_v20 import client


def prepare(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    route = path+'/repair-draft'
    response=client.post(route+'/context',json={'paths':['main.py']})
    assert response.status_code==200,response.text
    data=response.json(); file=data['context']['files'][0]
    body=dict(paths=['main.py'],context_fingerprint=data['context_fingerprint'],diagnosis='待验证：补充返回值',edits=[dict(path='main.py',before_sha256=file['before_sha256'],content='def run():\n    return 42\n')])
    return pid,issue,path,route,body


def test_draft_roundtrip(tmp_path,monkeypatch):
    import io,zipfile
    pid,issue,path,route,body=prepare(tmp_path,monkeypatch)
    baseline=read_baseline(pid)[1]
    preview=client.post(route+'/preview',json=body);assert preview.status_code==200,preview.text
    data=preview.json();assert not data['saved'] and not data['execution_allowed'] and not data['model_called'] and not data['diagnosis_verified']
    assert 'return 42' in data['changes']['main.py']
    assert client.get(path+'/workspace').json()['revisions']==[]
    saved=client.post(route+'/save',json={**body,'approval':data['approval'],'confirmed':True});assert saved.status_code==200,saved.text
    download=client.get(path+'/workspace/'+data['revision']);assert download.status_code==200
    with zipfile.ZipFile(io.BytesIO(download.content)) as z: assert z.read('main.py')==b'def run():\n    return 42\n'
    assert read_baseline(pid)[1]==baseline
    assert client.post(route+'/save',json={**body,'approval':data['approval'],'confirmed':True}).status_code==409


def test_scope_and_hash(tmp_path,monkeypatch):
    _,_,_,route,body=prepare(tmp_path,monkeypatch)
    for invalid in ['../main.py','new.py','README.md']:
        assert client.post(route+'/context',json={'paths':[invalid]}).status_code==409
    assert client.post(route+'/context',json={'paths':['main.py','main.py']}).status_code==409
    for k,v in [('path','new.py'),('before_sha256','0'*64),('content','def broken(:')]:
        b=copy.deepcopy(body);b['edits'][0][k]=v
        assert client.post(route+'/preview',json=b).status_code==409
    b=copy.deepcopy(body);b['edits']*=2
    assert client.post(route+'/preview',json=b).status_code==409


def test_approval_and_stale(tmp_path,monkeypatch):
    pid,issue,path,route,body=prepare(tmp_path,monkeypatch)
    x=client.post(route+'/preview',json=body).json()
    assert client.post(route+'/save',json={**body,'approval':x['approval'],'confirmed':False}).status_code==409
    assert client.post(route+'/save',json={**body,'diagnosis':'另一个诊断','approval':x['approval'],'confirmed':True}).status_code==409
    assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'复核撤销确认'}).status_code==200
    assert client.post(route+'/save',json={**body,'approval':x['approval'],'confirmed':True}).status_code==409


def test_auth_cross_project_and_sensitive(tmp_path,monkeypatch):
    pid,issue,path,route,body=prepare(tmp_path,monkeypatch)
    assert TestClient(app).post(route+'/context',json={'paths':['main.py']}).status_code==401
    other,_,_,_,_=prepare(tmp_path,monkeypatch)
    assert client.post(route.replace(f'/projects/{pid}/',f'/projects/{other}/')+'/preview',json=body).status_code in (404,409)
    b=copy.deepcopy(body);b['edits'][0]['content']='password = "sensitive1234"\n'
    assert client.post(route+'/preview',json=b).status_code==409
    assert client.post(route+'/preview',json={**body,'execute':True}).status_code==422


def test_transaction_rollback(tmp_path,monkeypatch):
    import pytest
    pid,issue,path,route,body=prepare(tmp_path,monkeypatch)
    data=client.post(route+'/preview',json=body).json()
    def fail(session,ctx):
        if any(isinstance(x,PrimarySnapshot) for x in session.new): raise RuntimeError('injected')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected'):
            client.post(route+'/save',json={**body,'approval':data['approval'],'confirmed':True})
    finally: event.remove(Session,'after_flush',fail)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid))==0
    assert client.post(route+'/save',json={**body,'approval':data['approval'],'confirmed':True}).status_code==200


def test_candidate_preserves_unselected_and_never_executes(tmp_path):
    import io,zipfile
    from app.udf25.repair_draft import candidate,Draft
    from app.udf25.workspace import sha
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        z.writestr('main.py','pass\n');z.writestr('other.py','unchanged = 1\n');z.writestr('README.md','unchanged')
    src=(None,stream.getvalue())
    payload={'files':[{'path':'main.py','before_sha256':sha(b'pass\n'),'content':'pass\n'}]}
    target=tmp_path/'must-not-exist'
    draft=Draft(paths=['main.py'],context_fingerprint='0'*64,diagnosis='hypothesis',edits=[{'path':'main.py','before_sha256':sha(b'pass\n'),'content':f'open({str(target)!r}, "w").write("bad")\n'}])
    a=candidate(src,payload,draft);b=candidate(src,payload,draft)
    assert a==b and not target.exists()
    with zipfile.ZipFile(io.BytesIO(a)) as z:
        assert z.read('other.py')==b'unchanged = 1\n' and z.read('README.md')==b'unchanged'

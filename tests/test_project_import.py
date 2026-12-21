import io
import zipfile
from local_http import TestClient
from app.main import app
from app.db import SessionLocal, ROOT
from app.models import Project, AuditLog
from app.project_import import ImportedBaseline
from sqlalchemy import select
from test_project_inspection import archive
from test_v20 import client

BASE='/api/project-inspection/'
HEAD={'Content-Type':'application/zip'}

def upload(path,raw,slug,approval=None):
    params={'name':'Import '+slug,'slug':slug}
    if approval is not None: params['approval']=approval
    return client.post(BASE+path,params=params,content=raw,headers=HEAD)

def test_register_filtered_snapshot_and_report(tmp_path):
    flag=tmp_path/'executed'
    raw=archive([('src/main.py',f'open({str(flag)!r},"w").write("bad")\n# TODO: implement'),('src/.env','SECRET'),('src/config.py','password="sensitive123456"'),('src/data/a.json','private'),('src/logo.png',b'not saved')])
    x=upload('import-preview',raw,'import-one').json()
    assert list(x['plan']['selected_sha256'])==['src/main.py']
    assert not flag.exists()
    assert not (ROOT/'projects'/'import-one').exists()
    assert not any(p['slug']=='import-one' for p in client.get('/api/projects').json())
    r=upload('register',raw,'import-one',x['approval_fingerprint']);assert r.status_code==200,r.text
    pid=r.json()['project_id']
    assert not flag.exists() and not (ROOT/'projects'/'import-one').exists()
    assert client.get(BASE+f'projects/{pid}/baseline').json()['plan']==x['plan']
    z=client.get(BASE+f'projects/{pid}/snapshot');assert z.status_code==200
    with zipfile.ZipFile(io.BytesIO(z.content)) as f: assert f.namelist()==['src/main.py'] and b'TODO' in f.read('src/main.py')
    with SessionLocal() as db:
        assert db.get(Project,pid).status=='import_review'
        assert db.scalar(select(AuditLog).where(AuditLog.target=='import-one')).detail==x['approval_fingerprint']
    assert upload('register',raw,'import-one',x['approval_fingerprint']).status_code==409


def test_changed_archive_or_identity_rejected():
    raw=archive([('x.py','x=1')]);x=upload('import-preview',raw,'import-two').json()
    assert upload('register',archive([('x.py','x=2')]),'import-two',x['approval_fingerprint']).status_code==409
    assert upload('register',raw,'import-three',x['approval_fingerprint']).status_code==409
    assert not any(p['slug'] in ('import-two','import-three') for p in client.get('/api/projects').json())


def test_denied_and_empty():
    raw=archive([('x.py','x=1')]);assert TestClient(app).post(BASE+'import-preview',params={'name':'Import unauthorized','slug':'import-denied'},content=raw,headers=HEAD).status_code==401
    assert upload('import-preview',archive([('../x.py','x=1')]),'import-denied').status_code==400
    assert upload('import-preview',archive([('x.py','password="sensitive123456"')]),'import-empty').status_code==400
    assert client.get(BASE+'projects/999999/baseline').status_code==404


def test_snapshot_tamper_rejected():
    raw=archive([('x.py','x=1')]);x=upload('import-preview',raw,'import-tamper').json()
    pid=upload('register',raw,'import-tamper',x['approval_fingerprint']).json()['project_id']
    with SessionLocal() as db:
        db.get(ImportedBaseline,pid).snapshot=b'tampered';db.commit()
    assert client.get(BASE+f'projects/{pid}/baseline').status_code==409
    assert client.get(BASE+f'projects/{pid}/snapshot').status_code==409


def test_transaction_rolls_back_on_snapshot_insert_failure():
    import pytest
    from sqlalchemy import event
    raw=archive([('x.py','x=1')]);x=upload('import-preview',raw,'import-rollback').json()
    def fail(*args):
        raise RuntimeError('synthetic snapshot write failure')
    event.listen(ImportedBaseline,'before_insert',fail)
    try:
        with pytest.raises(RuntimeError,match='synthetic snapshot write failure'):
            upload('register',raw,'import-rollback',x['approval_fingerprint'])
    finally:
        event.remove(ImportedBaseline,'before_insert',fail)
    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.slug=='import-rollback')) is None
        assert db.scalar(select(AuditLog).where(AuditLog.target=='import-rollback')) is None
    assert upload('register',raw,'import-rollback',x['approval_fingerprint']).status_code==200

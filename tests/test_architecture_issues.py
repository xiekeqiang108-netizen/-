from uuid import uuid4
from local_http import TestClient
from test_import_architecture import register, client, BASE
from test_import_issue_review import approve, body
from app.main import app
from app.db import SessionLocal
from app.import_architecture_issues import ArchitectureIssueLedger


def setup():
    pid=register([('a.py','import b\nimport mod\nimport requests\n# TODO: check\n'),('b.py','import a'),('mod.py','x=1'),('src/mod.py','x=2')],'arch-ledger-'+uuid4().hex[:10])
    root=BASE+f'projects/{pid}'
    p=client.get(root+'/issues-preview').json()
    assert client.post(root+'/issues',json={'fingerprint':p['approval_fingerprint']}).status_code==200
    return pid,root,p


def test_supplement_preserves_original_review():
    pid,root,original=setup()
    path=root+'/issue-reviews/'+original['plan']['issues'][0]['issue_id']
    first=approve(path,body());assert first.status_code==200,first.text
    pre=client.get(root+'/architecture-issues-preview');assert pre.status_code==200,pre.text
    x=pre.json();assert {i['code'] for i in x['plan']['issues']}=={'STATIC_CYCLE_REVIEW','AMBIGUOUS_IMPORT_REVIEW'}
    assert client.post(root+'/architecture-issues',json={'fingerprint':'0'*64}).status_code==409
    assert client.post(root+'/architecture-issues',json={'fingerprint':x['approval_fingerprint']}).status_code==200
    assert client.get(root+'/issues').json()==original
    assert client.get(root+'/architecture-issues').json()==x
    assert client.post(root+'/architecture-issues',json={'fingerprint':x['approval_fingerprint']}).status_code==409
    newpath=root+'/issue-reviews/'+x['plan']['issues'][0]['issue_id']
    r=approve(newpath,body());assert r.status_code==200,r.text
    assert r.json()['plan']['ledger_fingerprint']==x['approval_fingerprint']
    rows=client.get(root+'/issue-reviews').json()['issues']
    assert rows[0]['history'][0]['fingerprint']==first.json()['approval_fingerprint']
    assert all(not i['closed'] and not i['execution_allowed'] for i in rows)
    assert approve(path,body()).status_code==200


def test_supplement_tamper_and_authentication():
    pid,root,_=setup()
    x=client.get(root+'/architecture-issues-preview').json()
    assert TestClient(app).get(root+'/architecture-issues-preview').status_code==401
    assert client.post(root+'/architecture-issues',json={'fingerprint':x['approval_fingerprint']}).status_code==200
    with SessionLocal() as db:
        db.get(ArchitectureIssueLedger,pid).payload='{}';db.commit()
    assert client.get(root+'/architecture-issues').status_code==409
    assert client.get(root+'/issue-reviews').status_code==409

from local_http import TestClient
from test_import_issues import imported
from test_project_import import BASE
from test_v20 import client
from app.main import app
from app.db import SessionLocal
from app.import_issue_review import IssueReview
from app.models import AuditLog
from sqlalchemy import select


def setup():
    pid=imported(); path=BASE+f'projects/{pid}/issues'
    p=client.get(path+'-preview').json()
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    return pid,BASE+f'projects/{pid}/issue-reviews',p['plan']['issues'][0]['issue_id']


def body():
    return {'decision':'confirmed','priority':'P1','rationale':'人工检查确认缺少实现','acceptance':'新增真实业务测试并通过'}


def approve(path,data):
    pre=client.post(path+'/preview',json=data);assert pre.status_code==200,pre.text
    return client.post(path,json={**data,'fingerprint':pre.json()['approval_fingerprint']})


def test_review_revision_and_stale_approval():
    pid,root,i=setup();path=root+'/'+i
    assert client.get(root).json()['issues'][0]['status']=='needs_review'
    p=client.post(path+'/preview',json=body()).json()
    assert client.get(root).json()['issues'][0]['history']==[]
    assert client.post(path,json={**body(),'fingerprint':p['approval_fingerprint']}).status_code==200
    assert client.post(path,json={**body(),'fingerprint':p['approval_fingerprint']}).status_code==409
    r=approve(path,{'decision':'dismissed','rationale':'确认适用范围不同'});assert r.status_code==200,r.text
    item=client.get(root).json()['issues'][0]
    assert item['status']=='dismissed' and len(item['history'])==2
    assert not item['closed'] and not item['execution_allowed']
    assert item['history'][1]['payload']['previous_fingerprint']==p['approval_fingerprint']
    with SessionLocal() as db:
        assert len(db.scalars(select(AuditLog).where(AuditLog.action=='import.issue_reviewed',AuditLog.target==str(pid))).all())==2
    assert client.post(f'/api/projects/{pid}/clone-template').status_code==409


def test_invalid_and_cross_project_review():
    _,root,i=setup();_,other,_=setup();path=root+'/'+i
    assert client.post(path+'/preview',json={**body(),'acceptance':''}).status_code==422
    assert client.post(path+'/preview',json={**body(),'decision':'dismissed'}).status_code==422
    assert client.post(path+'/preview',json={**body(),'closed':True}).status_code==422
    p=client.post(path+'/preview',json=body()).json()
    assert client.post(other+'/'+i,json={**body(),'fingerprint':p['approval_fingerprint']}).status_code in (404,409)
    assert TestClient(app).get(root).status_code==401
    assert TestClient(app).post(path+'/preview',json=body()).status_code==401


def test_tampered_history_blocks_review():
    pid,root,i=setup();path=root+'/'+i
    assert approve(path,body()).status_code==200
    with SessionLocal() as db:
        db.get(IssueReview,(pid,i,1)).payload='{}';db.commit()
    assert client.get(root).status_code==409
    assert client.post(path+'/preview',json=body()).status_code==409

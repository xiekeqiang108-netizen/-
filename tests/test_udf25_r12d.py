"""Real API/DB with Docker substitute; no live model or container."""
from concurrent.futures import ThreadPoolExecutor
from app.db import SessionLocal
from app.udf25 import cumulative_test as ct, review_experience as ex
from test_udf25_r12c import CASE, frozen, fake, grant
from test_udf25_r11e import enabled, isolated_test_history, IMAGE
from test_udf25_r11d import fixture, repair, merge, request
from test_v20 import client
from local_http import TestClient
from app.main import app
BODY={'image_id':IMAGE}

def run(pid,i,url,rev,monkeypatch,output,case='business1'):
    fake(monkeypatch,output);g=grant(url,rev,case);return ct.run(pid,i,g['id'],g['fingerprint'])

def pair(monkeypatch,before='1\n',after='2\n',cases=None):
    pid,i,url,orig,issues,routes=fixture();iid=i['id'];frozen(url,cases);run(pid,iid,url,orig,monkeypatch,before)
    a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a));run(pid,iid,url,v,monkeypatch,after)
    return pid,iid,url,v,routes,a

def preview(url):return client.post(url+'/review-experiences/preview',json=BODY)
def approve(url,p):return client.post(url+'/review-experiences/approve',json={**BODY,'fingerprint':p['fingerprint'],'confirmed':True})
def list_(url):return client.get(url+'/review-experiences')

def test_approval_retrieval_withdrawal(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch);q=preview(url);assert q.status_code==200,q.text;p=q.json()
    assert p['observation']['kind']=='bounded_improvement_observation' and p['observation']['improved']==1
    assert 'expected_output' not in str(p) and not p['automatic_reuse'] and not p['production_ready']
    assert approve(url,p).status_code==200
    row=list_(url).json()['experiences'][0];assert row['current_evidence_valid'] and not row['withdrawn']
    assert TestClient(app).get(url+'/review-experiences').status_code==401
    w=client.post(url+'/review-experiences/'+row['id']+'/withdraw',json={'fingerprint':row['fingerprint'],'confirmed':True});assert w.status_code==200,w.text
    row=list_(url).json()['experiences'][0];assert row['withdrawn'] and not row['current_evidence_valid']
    assert preview(url).status_code==409

def test_regression_separate(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch,'2\n','4\n');p=preview(url).json();assert p['observation']['kind']=='regression_observation' and p['observation']['regressed']==1
    assert approve(url,p).status_code==200

def test_missing_and_disagreeing_cases(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch,cases=[CASE,dict(CASE,id='missing',args=['x'])]);assert preview(url).status_code==409
    pid,i,url,v,_,_=pair(monkeypatch);p=preview(url).json();run(pid,i,url,v,monkeypatch,'4\n');assert preview(url).status_code==409 and approve(url,p).status_code==409

def test_new_matching_evidence_invalidates_preview_and_stored(enabled,monkeypatch):
    pid,i,url,v,_,_=pair(monkeypatch);p=preview(url).json();run(pid,i,url,v,monkeypatch,'2\n');assert approve(url,p).status_code==409
    p=preview(url).json();assert approve(url,p).status_code==200
    run(pid,i,url,v,monkeypatch,'2\n');assert not list_(url).json()['experiences'][0]['current_evidence_valid']

def test_concurrent_and_cross_project(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch);p=preview(url).json();_,_,url2,_,_,_=pair(monkeypatch);assert approve(url2,p).status_code==409
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(lambda _:approve(url,p).status_code,range(2)))==[200,409]

def test_deleted_evidence_and_ledger(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch);p=preview(url).json();assert approve(url,p).status_code==200
    ident=p['observation']['cases'][0]['after_evidence'][0]['id']
    with SessionLocal() as db:db.delete(db.get(ct.CumulativeTest,ident));db.commit()
    assert not list_(url).json()['experiences'][0]['current_evidence_valid']
    with SessionLocal() as db:db.delete(db.get(ex.Experience,p['id']));db.commit()
    assert list_(url).status_code==409

def test_stale_source_and_unchanged_outcome(enabled,monkeypatch):
    _,_,url,_,_,_=pair(monkeypatch,'2\n','2\n');assert preview(url).status_code==409
    _,_,url,_,routes,a=pair(monkeypatch);p=preview(url).json();assert approve(url,p).status_code==200
    repair(routes['main.py'],'main.py','print(7)\n',parent=a)
    assert not list_(url).json()['experiences'][0]['current_evidence_valid']

def test_complete_suite_and_mixed_regression(enabled,monkeypatch):
    pid,i,url,orig,issues,routes=fixture();iid=i['id']
    frozen(url,[CASE,dict(CASE,id='second',args=['other'])]);run(pid,iid,url,orig,monkeypatch,'1\n');run(pid,iid,url,orig,monkeypatch,'2\n','second')
    a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a));run(pid,iid,url,v,monkeypatch,'2\n');run(pid,iid,url,v,monkeypatch,'4\n','second')
    q=preview(url);assert q.status_code==200,q.text;p=q.json()['observation'];assert p['kind']=='regression_observation' and p['case_count']==2 and p['improved']==p['regressed']==1
    assert client.post(url+'/review-experiences/preview',json={'image_id':'sha256:'+'c'*64}).status_code==409

def test_tampered_observation_and_wrong_ownership(enabled,monkeypatch):
    pid,i,url,_,_,_=pair(monkeypatch);p=preview(url).json();assert approve(url,p).status_code==200
    assert client.get(f'/api/v91/projects/{pid+999999}/new-project-draft/{i}/review-experiences').status_code==404
    with SessionLocal() as db:row=db.get(ex.Experience,p['id']);row.payload='{}';db.commit()
    assert list_(url).status_code==409

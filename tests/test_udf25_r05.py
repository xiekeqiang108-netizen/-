from concurrent.futures import ThreadPoolExecutor
import pytest
from local_http import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session
from app.main import app
from app.db import SessionLocal
from app.udf25 import authorization as auth
from test_udf25_authorization import prepared, preview, decide, client
from test_import_issue_review import approve as review_approve

IMAGE='sha256:'+'a'*64

def ready(tmp_path,monkeypatch):
    pid,issue,path,rev=prepared(tmp_path,monkeypatch); p=preview(path,rev)
    assert decide(path,p).status_code==200
    return pid,issue,path,rev,p

def pre(path,p,image=IMAGE):
    return client.post(path+'/'+p['id']+'/claim-preview',json={'image_id':image})

def take(path,p,q,**overrides):
    return client.post(path+'/'+p['id']+'/claim',json={'image_id':IMAGE,'fingerprint':q['fingerprint'],'confirmed':True}|overrides)

def test_claim_once_and_revocation(tmp_path,monkeypatch):
    _,_,path,rev,p=ready(tmp_path,monkeypatch); q=pre(path,p).json()
    assert q['plan']['policy']['network']=='none' and q['plan']['execution_allowed'] is False
    assert client.get(path).json()['intents'][0]['claim'] is None
    r=take(path,p,q); assert r.status_code==200,r.text
    assert r.json()['state']=='claimed_not_started' and r.json()['execution_allowed'] is False
    assert take(path,p,q).status_code==409 and pre(path,p).status_code==409
    q2=preview(path,rev); assert decide(path,q2).status_code==409
    assert decide(path,p,'revoke').status_code==200
    assert {x['state'] for x in client.get(path).json()['intents']}=={'revoked','pending_confirmation'}
    assert take(path,p,q).status_code==409
    assert decide(path,q2).status_code==200

def test_claim_fixed_policy_auth_and_stale(tmp_path,monkeypatch):
    pid,issue,path,rev,p=ready(tmp_path,monkeypatch); q=pre(path,p).json()
    assert pre(path,p,'latest').status_code==422
    assert take(path,p,q,image_id='sha256:'+'b'*64).status_code==409
    assert take(path,p,q,confirmed=False).status_code==409
    assert take(path,p,q,argv=['sh']).status_code==422
    assert TestClient(app).post(path+'/'+p['id']+'/claim',json={'image_id':IMAGE,'fingerprint':q['fingerprint'],'confirmed':True}).status_code==401
    _,_,other,_,_=ready(tmp_path,monkeypatch)
    assert take(other,p,q).status_code==404
    assert review_approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'人工重新复核撤销'}).status_code==200
    assert take(path,p,q).status_code==409

def test_claim_expiry(tmp_path,monkeypatch):
    _,_,path,_,p=ready(tmp_path,monkeypatch); q=pre(path,p).json()
    monkeypatch.setattr(auth,'now',lambda:p['plan']['expires_at'])
    assert take(path,p,q).status_code==409

def test_claim_parallel_and_audit(tmp_path,monkeypatch):
    _,_,path,_,p=ready(tmp_path,monkeypatch); q=pre(path,p).json()
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:take(path,p,q).status_code,range(2)))
    assert sorted(results)==[200,409]
    with SessionLocal() as db:
        row=db.get(auth.TestClaim,p['id']); assert row
        db.delete(row); db.commit()
    assert client.get(path).status_code==409
    assert take(path,p,q).status_code==409

def test_claim_atomic_failure_and_tamper(tmp_path,monkeypatch):
    _,_,path,_,p=ready(tmp_path,monkeypatch); q=pre(path,p).json()
    def fail(session,context,instances):
        if any(isinstance(x,auth.TestClaim) for x in session.new): raise RuntimeError('injected claim failure')
    event.listen(Session,'before_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected claim failure'): take(path,p,q)
    finally: event.remove(Session,'before_flush',fail)
    assert client.get(path).json()['intents'][0]['claim'] is None
    assert take(path,p,q).status_code==200
    with SessionLocal() as db:
        row=db.get(auth.TestClaim,p['id']); row.payload='{}'; db.commit()
    assert client.get(path).status_code==409

from app.udf25 import recovery_pair as pair

def test_pair_restore_to_fresh_directory(tmp_path,monkeypatch):
    pid,issue,_,rev=prepared(tmp_path,monkeypatch); p=pair.preview(pid,issue,rev)
    dest=tmp_path/'backup'; out=pair.create(pid,issue,rev,dest,p['fingerprint'])
    assert pair.verify(dest,out['fingerprint'])[0]['plan']['revision']==rev
    restore=tmp_path/'restore'; result=pair.restore(dest,out['fingerprint'],restore)
    assert result['activation_allowed'] is False
    assert (dest/'review-copy.sqlite').read_bytes()==(restore/'review-copy.sqlite').read_bytes()
    assert (dest/'candidate.zip').read_bytes()==(restore/'candidate.zip').read_bytes()
    with pytest.raises(FileExistsError): pair.restore(dest,out['fingerprint'],restore)
    with pytest.raises(FileExistsError): pair.create(pid,issue,rev,dest,p['fingerprint'])

def test_pair_tamper_and_wrong_approval(tmp_path,monkeypatch):
    pid,issue,_,rev=prepared(tmp_path,monkeypatch); p=pair.preview(pid,issue,rev); dest=tmp_path/'backup'
    with pytest.raises(ValueError,match='stale approval'): pair.create(pid,issue,rev,dest,'0'*64)
    assert not dest.exists()
    out=pair.create(pid,issue,rev,dest,p['fingerprint'])
    (dest/'candidate.zip').write_bytes(b'bad')
    with pytest.raises(ValueError,match='content mismatch'): pair.restore(dest,out['fingerprint'],tmp_path/'restore')
    assert not (tmp_path/'restore').exists()

def test_pair_stale_task(tmp_path,monkeypatch):
    pid,issue,_,rev=prepared(tmp_path,monkeypatch); p=pair.preview(pid,issue,rev)
    assert review_approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'人工重新复核撤销'}).status_code==200
    with pytest.raises(ValueError): pair.create(pid,issue,rev,tmp_path/'backup',p['fingerprint'])
    assert not (tmp_path/'backup').exists()

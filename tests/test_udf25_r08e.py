import io,json,zipfile
from concurrent.futures import ThreadPoolExecutor
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25.business_acceptance import BusinessRecord
from app.udf25.workspace import sha
from test_udf25_r08d import freeze,evidence
from test_udf25_r06d import setup_chain,draft,preview,save
from test_udf25_authorization import client
from test_udf25_r08b import toggle

SPEC={'cases':[{'id':'B1','procedure':'Run independently on a disposable test machine','expected':'Expected order amount'}]}
RESULT={'environment':'external test machine, owner declaration','outcomes':[{'id':'B1','baseline':'fail','candidate':'pass','evidence_sha256':'a'*64}]}

def submit(url,kind,body):
    p=client.post(url+'/'+kind+'-preview',json=body);assert p.status_code==200,p.text
    r=client.post(url+'/'+kind,json={**body,'fingerprint':p.json()['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    return r.json()

def setup(tmp_path,monkeypatch,attest=False):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch);a=path+'/independent-acceptance';b=path+'/business-acceptance';freeze(a);submit(b,'spec',SPEC);evidence(a)
    if attest:submit(b,'attest',RESULT)
    return pid,issue,path,route,root,b

def test_review_only_package(tmp_path,monkeypatch):
    *_,root,b=setup(tmp_path,monkeypatch,True)
    s=client.get(b).json();assert s['review_package_preconditions_met'] and not s['delivery_allowed'] and not s['independent_business_verified']
    p=client.get(b+'/export-preview').json();r=client.post(b+'/export',json={'fingerprint':p['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None and sha(z.read('candidate.zip'))==root
        m=json.loads(z.read('manifest.json'));assert m['review_only'] and not m['production_ready'] and not m['acceptance_allowed']
        for line in z.read('SHA256SUMS.txt').decode().splitlines():
            h,n=line.split('  ',1);assert sha(z.read(n))==h
        assert json.loads(z.read('owner_attestation.json'))['outcomes'][0]['candidate']=='pass'
    r2=client.post(b+'/export',json={'fingerprint':p['fingerprint'],'confirmed':True});assert r2.content==r.content

def test_missing_cases_and_no_owner(tmp_path,monkeypatch):
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);a=path+'/independent-acceptance';b=path+'/business-acceptance';freeze(a)
    assert TestClient(app).get(b).status_code==401
    for cases in [[dict(SPEC['cases'][0],id='bad')],SPEC['cases']*2]: assert client.post(b+'/spec-preview',json={'cases':cases}).status_code==409
    submit(b,'spec',SPEC);assert client.post(b+'/spec-preview',json=SPEC).status_code==409
    assert client.post(b+'/attest-preview',json=RESULT).status_code==409
    evidence(a)
    assert client.post(b+'/attest-preview',json={**RESULT,'outcomes':[dict(RESULT['outcomes'][0],evidence_sha256='bad')]}).status_code==422
    assert client.post(b+'/attest-preview',json={**RESULT,'outcomes':[dict(RESULT['outcomes'][0],id='bad')]}).status_code==409

def test_failed_attestation_blocks_export(tmp_path,monkeypatch):
    *_,b=setup(tmp_path,monkeypatch);x={**RESULT,'outcomes':[dict(RESULT['outcomes'][0],candidate='fail')]};submit(b,'attest',x)
    assert not client.get(b).json()['review_package_preconditions_met'];assert client.get(b+'/export-preview').status_code==409
    assert client.post(b+'/attest-preview',json=RESULT).status_code==409

def test_epoch_and_revision_invalidates(tmp_path,monkeypatch):
    _,_,path,route,root,b=setup(tmp_path,monkeypatch,True);p=client.get(b+'/export-preview').json()
    assert toggle(path,'pause').status_code==200;assert client.post(b+'/export',json={'fingerprint':p['fingerprint'],'confirmed':True}).status_code==409
    assert toggle(path,'resume').status_code==200;assert not client.get(b).json()['review_package_preconditions_met']
    evidence(path+'/independent-acceptance');submit(b,'attest',RESULT)
    d=draft(route,root,2);q=preview(route,d);assert save(route,d,q).status_code==200
    assert not client.get(b).json()['review_package_preconditions_met'];assert client.get(b+'/export-preview').status_code==409

def test_history_tamper_and_deletion(tmp_path,monkeypatch):
    pid,issue,*_,b=setup(tmp_path,monkeypatch,True)
    with SessionLocal() as db:
        row=db.query(BusinessRecord).filter_by(project_id=pid,issue=issue,kind='attest').one();row.payload='{}';db.commit()
    assert client.get(b).status_code==409
    with SessionLocal() as db:
        row=db.query(BusinessRecord).filter_by(project_id=pid,issue=issue,kind='attest').one();db.delete(row);db.commit()
    assert client.get(b).status_code==409

def test_concurrent_and_cross_scope(tmp_path,monkeypatch):
    *_,b=setup(tmp_path,monkeypatch);p=client.post(b+'/attest-preview',json=RESULT).json();body={**RESULT,'fingerprint':p['fingerprint'],'confirmed':True}
    *_,other=setup(tmp_path,monkeypatch);assert client.post(other+'/attest',json=body).status_code==409
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda _:client.post(b+'/attest',json=body).status_code,range(2)))==[200,409]

def test_static_failure_blocks_export_even_with_pass_claim(tmp_path,monkeypatch):
    from test_udf25_r08d import cases
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);a=path+'/independent-acceptance';b=path+'/business-acceptance'
    cs=cases();cs[1]['path']='missing.py';freeze(a,cs);submit(b,'spec',SPEC);evidence(a);submit(b,'attest',RESULT)
    assert not client.get(b).json()['review_package_preconditions_met'];assert client.get(b+'/export-preview').status_code==409

def test_unresolved_guard_and_transaction_rollback(tmp_path,monkeypatch):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from fastapi import HTTPException
    import app.udf25.business_acceptance as module
    import pytest
    *_,b=setup(tmp_path,monkeypatch);p=client.post(b+'/attest-preview',json=RESULT).json();body={**RESULT,'fingerprint':p['fingerprint'],'confirmed':True}
    def fail(session,ctx):
        if any(isinstance(x,BusinessRecord) for x in session.new): raise RuntimeError('injected business evidence failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected business evidence failure'): client.post(b+'/attest',json=body)
    finally: event.remove(Session,'after_flush',fail)
    assert client.get(b).json()['attestations']==[]
    assert client.post(b+'/attest',json=body).status_code==200
    q=client.get(b+'/export-preview').json()
    def blocked(*args): raise HTTPException(409,'unresolved run')
    monkeypatch.setattr(module,'no_unresolved',blocked)
    assert not client.get(b).json()['review_package_preconditions_met'];assert client.post(b+'/export',json={'fingerprint':q['fingerprint'],'confirmed':True}).status_code==409

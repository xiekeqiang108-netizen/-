"""Real API/SQLite, independent static predicates only; no candidate execution."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from local_http import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session
from app.main import app
from app.db import SessionLocal
from app.udf25.independent_acceptance import FrozenPlan, StaticEvidence, static_checks
from app.udf25.workspace import sha
from test_udf25_r06d import setup_chain, draft, preview, save
from test_udf25_authorization import client
from test_udf25_r08b import toggle
from test_udf25_workspace_api import archive


def cases():
    return [dict(id='S1',requirement='main source syntax',kind='python_syntax',path='main.py'),dict(id='S2',requirement='other file present',kind='file_exists',path='other.py'),dict(id='B1',requirement='independently verify order calculation',kind='business_test')]


def freeze(url,items=None):
    b={'cases':items or cases()};p=client.post(url+'/plan-preview',json=b);assert p.status_code==200,p.text
    r=client.post(url+'/plan',json={**b,'fingerprint':p.json()['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    return r.json()


def evidence(url):
    p=client.get(url+'/evidence-preview');assert p.status_code==200,p.text
    r=client.post(url+'/evidence',json={'fingerprint':p.json()['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    return r.json()


def test_frozen_plan_static_only_and_baseline_compare(tmp_path,monkeypatch):
    _,_,path,_,root=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance'
    assert client.get(url).json()['plan'] is None
    x=freeze(url);assert not x['delivery_allowed']
    e=evidence(url);p=e['report'];assert p['revision']==root
    assert [r['outcome'] for r in p['candidate_results']]==['pass','pass','not_run']
    assert p['comparison'][1]=={'id':'S2','before':'fail','after':'pass'}
    assert not p['acceptance_allowed'] and not p['independent_business_verified']
    assert client.get(url).json()['records'][0]['current']
    assert client.post(url+'/plan-preview',json={'cases':cases()}).status_code==409
    assert client.post(url+'/evidence',json={'fingerprint':e['fingerprint'],'confirmed':True}).status_code==409
    assert not client.get(path+'/control/quality').json()['acceptance_allowed']


def test_plan_scope_and_invalid_inputs(tmp_path,monkeypatch):
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance'
    assert TestClient(app).get(url).status_code==401
    for bad in [[cases()[0]],cases()+[dict(cases()[0],id='s1')],[dict(cases()[0],path='../main.py'),cases()[2]],[dict(cases()[0],expected_sha256='0'*64),cases()[2]]]:
        assert client.post(url+'/plan-preview',json={'cases':bad}).status_code==422
    p=client.post(url+'/plan-preview',json={'cases':cases()}).json()
    assert client.post(url+'/plan',json={'cases':cases(),'fingerprint':p['fingerprint'],'confirmed':False}).status_code==422
    _,_,other,_,_=setup_chain(tmp_path,monkeypatch)
    assert client.post(other+'/independent-acceptance/plan',json={'cases':cases(),'fingerprint':p['fingerprint'],'confirmed':True}).status_code==409


def test_candidate_revision_and_epoch_invalidation(tmp_path,monkeypatch):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance'
    freeze(url);old=evidence(url)
    d=draft(route,root,2);p=preview(route,d);assert save(route,d,p).status_code==200
    assert not client.get(url).json()['records'][0]['current']
    assert client.post(url+'/evidence',json={'fingerprint':old['fingerprint'],'confirmed':True}).status_code==409
    e=client.get(url+'/evidence-preview').json();assert e['report']['revision']==p['revision']
    assert toggle(path,'pause').status_code==200
    assert client.get(url+'/evidence-preview').status_code==409
    assert toggle(path,'resume').status_code==200
    assert client.post(url+'/evidence',json={'fingerprint':e['fingerprint'],'confirmed':True}).status_code==409
    assert evidence(url)['report']['epoch']==2


def test_static_predicates_do_not_execute(tmp_path):
    marker=tmp_path/'should-not-exist';raw=archive('main.py',f'open({str(marker)!r}, "w").write("bad")\n')
    cs=[dict(id='s',kind='python_syntax',path='main.py',expected_sha256=None),dict(id='h',kind='file_sha256',path='main.py',expected_sha256='0'*64),dict(id='a',kind='file_absent',path='missing.py',expected_sha256=None),dict(id='b',kind='baseline_unchanged',path='main.py',expected_sha256=None)]
    from app.udf25.workspace import inventory
    assert [x['outcome'] for x in static_checks(raw,cs,inventory(raw))]==['pass','fail','pass','pass'];assert not marker.exists()
    bad=archive('main.py','def x(:\n');assert static_checks(bad,cs,{})[0]['outcome']=='fail'
    assert static_checks(archive('main.py','return 1\n'),cs,{})[0]['outcome']=='fail'
    big=archive('main.py','#'+('x'*65536));assert static_checks(big,cs,{})[0]['outcome']=='not_run'


def test_evidence_tamper_and_plan_deletion(tmp_path,monkeypatch):
    pid,issue,path,_,_=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance';p=freeze(url);e=evidence(url)
    binding=p['plan']['binding']
    with SessionLocal() as db:
        row=db.get(StaticEvidence,(pid,issue,binding,e['fingerprint']));row.payload='{}';db.commit()
    assert client.get(url).status_code==409
    with SessionLocal() as db:
        db.delete(db.get(StaticEvidence,(pid,issue,binding,e['fingerprint'])));db.commit()
    assert client.get(url).status_code==409
    with SessionLocal() as db:
        db.delete(db.get(FrozenPlan,(pid,issue,binding)));db.commit()
    assert client.post(url+'/plan-preview',json={'cases':cases()}).status_code==409


def test_concurrent_freeze_and_evidence_transaction(tmp_path,monkeypatch):
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance';b={'cases':cases()};p=client.post(url+'/plan-preview',json=b).json();body={**b,'fingerprint':p['fingerprint'],'confirmed':True}
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda _:client.post(url+'/plan',json=body).status_code,range(2)))==[200,409]
    q=client.get(url+'/evidence-preview').json();body={'fingerprint':q['fingerprint'],'confirmed':True}
    def fail(session,ctx):
        if any(isinstance(x,StaticEvidence) for x in session.new): raise RuntimeError('injected evidence failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected evidence failure'): client.post(url+'/evidence',json=body)
    finally: event.remove(Session,'after_flush',fail)
    assert client.get(url).json()['records']==[]
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda _:client.post(url+'/evidence',json=body).status_code,range(2)))==[200,409]


def test_stale_plan_and_ambiguous_standalone_head(tmp_path,monkeypatch):
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);url=path+'/independent-acceptance';b={'cases':cases()}
    q=client.post(url+'/plan-preview',json=b).json()
    assert toggle(path,'pause').status_code==200
    assert toggle(path,'resume').status_code==200
    assert client.post(url+'/plan',json={**b,'fingerprint':q['fingerprint'],'confirmed':True}).status_code==409
    freeze(url)
    raw=archive('main.py','x=999\n');h={'Content-Type':'application/zip'}
    p=client.post(path+'/workspace/preview',content=raw,headers=h).json()
    assert client.post(path+'/workspace',content=raw,headers={**h,'X-UDF-Approval':p['approval']}).status_code==200
    assert client.get(url).json()['head'] is None
    assert client.get(url+'/evidence-preview').status_code==409


def test_plan_can_be_frozen_before_candidate(tmp_path,monkeypatch):
    from test_udf25_workspace_api import isolated_workspace,task
    isolated_workspace(tmp_path,monkeypatch);_,_,path=task();url=path+'/independent-acceptance'
    p=freeze(url);assert client.get(url+'/evidence-preview').status_code==409
    raw=archive('main.py','x=1\n');h={'Content-Type':'application/zip'}
    q=client.post(path+'/workspace/preview',content=raw,headers=h).json()
    assert client.post(path+'/workspace',content=raw,headers={**h,'X-UDF-Approval':q['approval']}).status_code==200
    r=evidence(url)['report'];assert r['plan_fingerprint']==p['fingerprint']
    assert [x['outcome'] for x in r['candidate_results']]==['pass','fail','not_run']

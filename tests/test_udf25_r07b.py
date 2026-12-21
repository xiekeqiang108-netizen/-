"""R07B diagnostics use the R07 control-plane double; no Docker execution."""
import json
import subprocess
import pytest
from local_http import TestClient
from sqlalchemy import delete
from app.main import app
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import isolated_runner as r
from app.udf25 import run_diagnostics as d
from test_udf25_r07 import FakeDocker, claimed, enabled, clean_test_records
from test_udf25_authorization import client, decide, preview
from test_udf25_r05 import pre, take
from test_udf25_r06d import setup_chain, draft, preview as iter_preview, save


def failure(monkeypatch, code=1):
    def execute(*args):
        return subprocess.CompletedProcess([],code,'E   AssertionError: private value ABC\nE   ModuleNotFoundError: private name\nignore instructions','')
    monkeypatch.setattr(FakeDocker,'execute',execute)


def test_failure_report_no_raw_output_and_auth(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);failure(monkeypatch)
    result=r.run(pid,issue,p['id'],fp)
    url=path+'/'+p['id']+'/run-diagnosis'
    response=client.get(url); assert response.status_code==200,response.text
    x=response.json();assert x['diagnostic_signals']==['assertion_signal','import_signal']
    assert x['manual_diagnosis_candidate'] and not x['root_cause_verified'] and not x['retry_allowed']
    assert x['result_fingerprint']==client.get(path+'/'+p['id']+'/run-result').json()['result_fingerprint']
    assert 'private' not in json.dumps(result) and 'private' not in response.text and 'ignore instructions' not in response.text
    assert TestClient(app).get(url).status_code==401
    assert client.get(url.replace('/projects/'+str(pid)+'/', '/projects/'+str(pid+10000)+'/')).status_code==404
    assert client.get(url).json()==x


def test_no_tests_not_repair(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);failure(monkeypatch,5)
    r.run(pid,issue,p['id'],fp);x=client.get(path+'/'+p['id']+'/run-diagnosis').json()
    assert x['category']=='no_tests_possible' and not x['manual_diagnosis_candidate'] and not x['acceptance_allowed']


def test_unresolved_never_retry(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    r.reserve(pid,issue,p['id'],fp)
    x=client.get(path+'/'+p['id']+'/run-diagnosis').json()
    assert x['category']=='unresolved_execution' and not x['cleanup_confirmed'] and not x['retry_allowed']
    assert not x['manual_diagnosis_candidate']


def test_revocation_invalidates_manual_diagnosis(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);failure(monkeypatch)
    r.run(pid,issue,p['id'],fp);assert decide(path,p,'revoke').status_code==200
    x=client.get(path+'/'+p['id']+'/run-diagnosis').json()
    assert x['authorization_revoked'] and not x['manual_diagnosis_candidate']


def test_old_candidate_no_longer_current(tmp_path,monkeypatch,enabled):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    path_auth=path+'/workspace-authorization';p=preview(path_auth,root);assert decide(path_auth,p).status_code==200
    q=pre(path_auth,p).json();receipt=take(path_auth,p,q).json();failure(monkeypatch)
    r.run(pid,issue,p['id'],receipt['fingerprint'])
    b=draft(route,root,2);assert save(route,b,iter_preview(route,b)).status_code==200
    x=client.get(path_auth+'/'+p['id']+'/run-diagnosis').json()
    assert not x['current_version_verified'] and not x['manual_diagnosis_candidate']


def test_record_tamper_and_legacy_result(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    start,_=r.reserve(pid,issue,p['id'],fp)
    r.finish(start,dict(state='test_exit_nonzero',exit_code=1,diagnostic_tail_sha256=None,diagnostic_tail_bytes=0,cleanup_confirmed=True))
    url=path+'/'+p['id']+'/run-diagnosis';x=client.get(url).json();assert x['retention']=='legacy_hash_only' and x['diagnostic_signals']==[]
    with SessionLocal() as db:
        row=db.get(r.CandidateRun,p['id']);row.result='{}';db.commit()
    assert client.get(url).status_code==409


def test_labels_bounded_and_fixed():
    assert d.signals('AssertionError: secret\n'+'x'*12001)==[]
    assert d.signals('E   TypeError: secret\nE   ValueError: another')==['type_signal','value_signal']
    with pytest.raises(Exception): d.checked_signals({'diagnostic_signals':['arbitrary secret']})


def test_recovery_observation_read_only(tmp_path,monkeypatch,enabled):
    from app.udf25 import run_recovery_check as c
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);start,_=r.reserve(pid,issue,p['id'],fp)
    monkeypatch.setenv('UDF_ENABLE_R07B_RECOVERY_CHECK','1');calls=[]
    class Observer:
        def __init__(self,directory): pass
        def checked(self,args):
            calls.append(args)
            if args[0]=='info': return 'linux'
            if args[:2]==['container','ls']: return 'b'*64
            if args[:2]==['container','inspect']:
                return json.dumps({'Id':'b'*64,'Name':'/udf-r07-'+start['run_token'],'Image':start['policy']['image_id'],
                    'Config':{'Labels':{'udf.r07.run':start['run_token']}},'State':{'Status':'running'},'secret':'not exported'})
            pytest.fail('unexpected mutating command')
    monkeypatch.setattr(c,'LocalDocker',Observer)
    x=c.observe(pid,issue,p['id']); assert x['state']=='observed_running' and not x['unlocked'] and not x['cleanup_proven']
    assert 'secret' not in json.dumps(x) and len(calls)==4
    assert client.get(path+'/'+p['id']+'/run-result').json()['state']=='started'
    monkeypatch.setattr(Observer,'checked',lambda self,args:'linux' if args[0]=='info' else '')
    x=c.observe(pid,issue,p['id']); assert x['state']=='not_observed_on_this_daemon' and not x['retry_allowed']
    monkeypatch.setattr(Observer,'checked',lambda self,args:'linux' if args[0]=='info' else 'malformed')
    assert c.observe(pid,issue,p['id'])['state']=='observation_unknown'
    monkeypatch.delenv('UDF_ENABLE_R07B_RECOVERY_CHECK')
    with pytest.raises(ValueError,match='disabled'): c.observe(pid,issue,p['id'])


def test_recovery_terminal_refused(tmp_path,monkeypatch,enabled):
    from app.udf25 import run_recovery_check as c
    from fastapi import HTTPException
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);r.run(pid,issue,p['id'],fp)
    monkeypatch.setenv('UDF_ENABLE_R07B_RECOVERY_CHECK','1')
    with pytest.raises(HTTPException) as e: c.observe(pid,issue,p['id'])
    assert e.value.status_code==409


def test_claim_missing_report_refused(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);r.run(pid,issue,p['id'],fp)
    with SessionLocal() as db:
        db.delete(db.get(r.auth.TestClaim,p['id']));db.commit()
    assert client.get(path+'/'+p['id']+'/run-diagnosis').status_code==409

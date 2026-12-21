"""Test database and Docker substitute only; never execute candidate code."""
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from local_http import TestClient
from sqlalchemy import delete
from app.main import app
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import cumulative_test as ct, isolated_runner as r
from test_udf25_r11d import fixture, repair, merge, request
from test_udf25_r08b import toggle
from test_v20 import client

IMAGE='sha256:'+'a'*64

@pytest.fixture(autouse=True)
def isolated_test_history():
    yield
    with SessionLocal() as db:
        db.execute(delete(ct.CumulativeTest));db.execute(delete(AuditLog).where(AuditLog.action==ct.ACTION));db.commit()

class FakeDocker:
    def __init__(self,directory): self.directory=directory
    def preflight(self,policy): assert policy['image_id']==IMAGE
    def create(self,start,directory):
        assert directory.parent==self.directory
        assert (directory/'main.py').read_text()=='print(2)\n'
        assert (directory/'core.py').read_text()=='def f(): return 3\n'
        assert start['policy']==ct.auth.isolation_policy(IMAGE)
        return 'b'*64
    def verify_container(self,start,ident,directory): assert ident=='b'*64
    def execute(self,ident,timeout):
        assert ident=='b'*64 and timeout==60
        return subprocess.CompletedProcess([],0,'candidate-controlled fake success','')
    def cleanup(self,start,ident): return True

@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv('UDF_ENABLE_R11E_LOCAL_RUNNER','1');monkeypatch.setattr(r,'LocalDocker',FakeDocker)

def project():
    pid,i,url,orig,issues,routes=fixture()
    a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a))
    b=repair(routes['core.py'],'core.py','def f(): return 3\n');v=merge(url,request(issues['core.py'],v,b))
    return pid,i['id'],url,v,routes,a

def preview(url,rev):
    res=client.post(url+'/cumulative-tests/preview',json={'revision':rev,'image_id':IMAGE});assert res.status_code==200,res.text
    return res.json()

def decision(url,p,action='approve'):
    return client.post(url+'/cumulative-tests/'+p['id']+'/'+action,json={'confirmed':True,'fingerprint':p['fingerprint']})

def approved(url,rev):
    q=decision(url,preview(url,rev));assert q.status_code==200,q.text;return q.json()

def test_run_complete_cumulative_snapshot_and_replay(enabled):
    pid,i,url,v,_,_=project();p=approved(url,v)
    result=ct.run(pid,i,p['id'],p['fingerprint'])
    assert result['state']=='exit_zero_unverified' and result['cleanup_confirmed']
    assert result['diagnostic_tail_sha256']==ct.sha(b'candidate-controlled fake success')
    assert 'fake success' not in json.dumps(result) and not result['acceptance_allowed'] and not result['independent_business_verified']
    s=client.get(url+'/cumulative-tests').json()['tests'][0]
    assert s['current_version_verified'] and s['result']==result and not s['diagnosis']['manual_review_candidate']
    with pytest.raises(HTTPException):ct.run(pid,i,p['id'],p['fingerprint'])
    assert TestClient(app).get(url+'/cumulative-tests').status_code==401


def test_failure_signal_and_manual_only(enabled,monkeypatch):
    pid,i,url,v,routes,a=project();p=approved(url,v)
    monkeypatch.setattr(FakeDocker,'execute',lambda *args:subprocess.CompletedProcess([],1,'E ImportError confidential text',''))
    result=ct.run(pid,i,p['id'],p['fingerprint']);assert result['state']=='test_exit_nonzero'
    s=client.get(url+'/cumulative-tests').json()['tests'][0]
    assert s['diagnosis']['signals']==['import_signal'] and s['diagnosis']['manual_review_candidate']
    assert not s['diagnosis']['root_cause_verified'] and not s['automatic_repair']
    assert 'confidential text' not in json.dumps(s)
    repair(routes['main.py'],'main.py','print(9)\n',parent=a)
    s=client.get(url+'/cumulative-tests').json()['tests'][0]
    assert not s['current_version_verified'] and not s['diagnosis']['manual_review_candidate']


def test_preflight_and_default_disabled(enabled,monkeypatch):
    pid,i,url,v,_,_=project();p=approved(url,v);monkeypatch.delenv('UDF_ENABLE_R11E_LOCAL_RUNNER')
    with pytest.raises(ValueError,match='disabled'):ct.run(pid,i,p['id'],p['fingerprint'])
    monkeypatch.setenv('UDF_ENABLE_R11E_LOCAL_RUNNER','1')
    def fail(*args):raise ValueError('missing image')
    monkeypatch.setattr(FakeDocker,'preflight',fail)
    with pytest.raises(ValueError,match='missing image'):ct.run(pid,i,p['id'],p['fingerprint'])
    assert client.get(url+'/cumulative-tests').json()['tests'][0]['state']=='approved'


def test_stale_pause_resume_and_revoked(enabled):
    pid,i,url,v,routes,_=project();p=approved(url,v)
    assert toggle(routes['main.py'],'pause').status_code==200
    with pytest.raises(HTTPException):ct.run(pid,i,p['id'],p['fingerprint'])
    assert toggle(routes['main.py'],'resume').status_code==200
    with pytest.raises(HTTPException):ct.run(pid,i,p['id'],p['fingerprint'])
    assert decision(url,p,'revoke').status_code==200
    with pytest.raises(HTTPException):ct.run(pid,i,p['id'],p['fingerprint'])


def test_expired_and_cross_project(enabled,monkeypatch):
    pid,i,url,v,_,_=project();p=preview(url,v);pid2,i2,url2,_,_,_=project()
    assert decision(url2,p).status_code==404
    assert client.post(url+'/cumulative-tests/preview',json={'revision':'0'*64,'image_id':IMAGE}).status_code==409
    assert client.post(url+'/cumulative-tests/preview',json={'revision':v,'image_id':'latest'}).status_code==422
    monkeypatch.setattr(ct.auth,'now',lambda:p['plan']['expires_at'])
    assert decision(url,p).status_code==409


def test_concurrent_start_global_block_and_missing_history(enabled):
    pid,i,url,v,_,_=project();p=approved(url,v)
    def take(_):
        try:ct.reserve(pid,i,p['id'],p['fingerprint']);return 200
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(take,range(2)))==[200,409]
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='未确认'):r.check_available(db,'unrelated')
        db.delete(db.get(ct.CumulativeTest,p['id']));db.commit()
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='历史缺失'):r.check_available(db,'unrelated')


def test_cleanup_unknown_blocks_all_runs(enabled,monkeypatch):
    pid,i,url,v,_,_=project();p=approved(url,v);q=approved(url,v)
    def fail(*args):raise subprocess.TimeoutExpired('create',10)
    monkeypatch.setattr(FakeDocker,'create',fail)
    result=ct.run(pid,i,p['id'],p['fingerprint']);assert result['state']=='cleanup_unconfirmed' and not result['cleanup_confirmed']
    with pytest.raises(HTTPException,match='未确认'):ct.run(pid,i,q['id'],q['fingerprint'])
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='未确认'):r.check_available(db,'unrelated')


def test_stale_during_execution_and_tampered_result(enabled,monkeypatch):
    pid,i,url,v,routes,_=project();p=approved(url,v);original=FakeDocker.execute
    def pause(self,ident,timeout):
        assert toggle(routes['main.py'],'pause').status_code==200
        return original(self,ident,timeout)
    monkeypatch.setattr(FakeDocker,'execute',pause)
    result=ct.run(pid,i,p['id'],p['fingerprint']);assert result['state']=='stale'
    with SessionLocal() as db:
        row=db.get(ct.CumulativeTest,p['id']);e=json.loads(row.events);e[-1]['result']['state']='exit_zero_unverified';row.events=ct.canonical(e);db.commit()
    assert client.get(url+'/cumulative-tests').status_code==409


def test_merge_blocked_when_cumulative_started(enabled):
    pid,i,url,v,routes,a=project();p=approved(url,v)
    ct.reserve(pid,i,p['id'],p['fingerprint'])
    # Resume shares the same unresolved gate as merge.
    assert toggle(routes['main.py'],'pause').status_code==200
    assert toggle(routes['main.py'],'resume').status_code==409


def test_old_runner_unresolved_blocks_cumulative(monkeypatch,enabled):
    from test_udf25_r07 import claimed
    # Avoid production Docker and preserve only test DB records.
    import tempfile
    from pathlib import Path
    pid,i,url,v,_,_=project();p=approved(url,v)
    with tempfile.TemporaryDirectory() as tmp:
        op,issue,_,grant,fp=claimed(Path(tmp),monkeypatch)
        r.reserve(op,issue,grant['id'],fp)
    try:
        with pytest.raises(HTTPException,match='未确认'):ct.run(pid,i,p['id'],p['fingerprint'])
    finally:
        with SessionLocal() as db:
            db.execute(delete(r.CandidateRun));db.execute(delete(AuditLog).where(AuditLog.action.in_([r.START,r.FINISH])));db.commit()


def test_stop_marker_before_signal_and_stale_finish(enabled,monkeypatch):
    from app.udf25 import run_stop
    pid,i,url,v,_,_=project();p=approved(url,v)
    start,raw=ct.reserve(pid,i,p['id'],p['fingerprint'])
    monkeypatch.setenv('UDF_ENABLE_R11E_LOCAL_STOP','1')
    def signal(docker,start_arg):
        with SessionLocal() as db:
            _,events=ct.get_row(db,pid,i,p['id']);assert events[-1]['event']=='stop_requested'
        assert start_arg==start
        return 'kill_acknowledged'
    monkeypatch.setattr(run_stop,'signal_container',signal)
    plan=ct.stop(pid,i,p['id'])
    with pytest.raises(HTTPException):ct.stop(pid,i,p['id'],'0'*64)
    result=ct.stop(pid,i,p['id'],plan['approval']);assert result['signal_status']=='kill_acknowledged' and not result['cleanup_proven']
    with pytest.raises(HTTPException):ct.stop(pid,i,p['id'],plan['approval'])
    with pytest.raises(HTTPException):ct.fresh(start)
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='未确认'):r.check_available(db,'')
    outcome=ct.finish(start,dict(state='exit_zero_unverified',exit_code=0,cleanup_confirmed=True,diagnostic_tail_sha256=None,diagnostic_tail_bytes=0))
    assert outcome['state']=='stale' and outcome['stop_request_fingerprint']==result['stop_request_fingerprint']
    assert client.get(url+'/cumulative-tests').json()['tests'][0]['stop_requested']
    with SessionLocal() as db: r.check_available(db,'')


def test_stop_disabled_and_unknown_cleanup_still_blocks(enabled,monkeypatch):
    pid,i,url,v,_,_=project();p=approved(url,v);start,raw=ct.reserve(pid,i,p['id'],p['fingerprint'])
    monkeypatch.delenv('UDF_ENABLE_R11E_LOCAL_STOP',raising=False)
    with pytest.raises(ValueError,match='disabled'):ct.stop(pid,i,p['id'])
    monkeypatch.setenv('UDF_ENABLE_R11E_LOCAL_STOP','1')
    plan=ct.stop(pid,i,p['id'])
    from app.udf25 import run_stop
    def fail(*args):raise ValueError('no engine')
    monkeypatch.setattr(run_stop,'signal_container',fail)
    s=ct.stop(pid,i,p['id'],plan['approval']);assert s['signal_status']=='signal_unconfirmed'
    result=ct.finish(start,dict(state='cleanup_unconfirmed',exit_code=None,cleanup_confirmed=False,diagnostic_tail_sha256=None,diagnostic_tail_bytes=0))
    assert result['state']=='cleanup_unconfirmed'
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='未确认'):r.check_available(db,'')

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import delete
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import isolated_runner as r, run_stop as stop
from test_udf25_r07 import FakeDocker, claimed, enabled, clean_test_records
from test_udf25_authorization import client

@pytest.fixture(autouse=True)
def stop_cleanup(clean_test_records):
    yield
    with SessionLocal() as db:
        db.execute(delete(r.CandidateStop));db.execute(delete(AuditLog).where(AuditLog.action==r.STOP_REQUEST));db.commit()

@pytest.fixture
def allowed(monkeypatch,enabled):
    monkeypatch.setenv('UDF_ENABLE_R10C_LOCAL_STOP','1')


def running(tmp_path,monkeypatch):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    start,_=r.reserve(pid,issue,p['id'],fp)
    return pid,issue,path,p,fp,start


def test_stop_before_start_and_replay(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp,start=running(tmp_path,monkeypatch)
    preview=stop.preview(pid,issue,p['id'])
    with pytest.raises(HTTPException): stop.reserve_stop(pid,issue,p['id'],'0'*64)
    _,marker=stop.reserve_stop(pid,issue,p['id'],preview['approval'])
    with pytest.raises(HTTPException,match='停止'): r.fresh(start)
    with pytest.raises(HTTPException): stop.reserve_stop(pid,issue,p['id'],preview['approval'])
    result=r.finish(start,dict(state='exit_zero_unverified',exit_code=0,cleanup_confirmed=True))
    assert result['state']=='stale' and result['stop_request_fingerprint']==marker
    record=client.get(path+'/'+p['id']+'/run-result').json()
    assert record['stop_request']['fingerprint']==marker and not record['acceptance_allowed']


def test_stop_during_execution(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    old=FakeDocker.execute
    def execute(self,ident,timeout):
        plan=stop.preview(pid,issue,p['id'])
        result=stop.request(pid,issue,p['id'],plan['approval'])
        assert result['signal_status']=='signal_unconfirmed' and not result['unlocked']
        return old(self,ident,timeout)
    monkeypatch.setattr(FakeDocker,'execute',execute)
    assert r.run(pid,issue,p['id'],fp)['state']=='stale'


def test_stop_concurrent_and_cross_project(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp,start=running(tmp_path,monkeypatch)
    with pytest.raises(HTTPException): stop.preview(pid+999,issue,p['id'])
    plan=stop.preview(pid,issue,p['id'])
    def attempt(i):
        try: stop.reserve_stop(pid,issue,p['id'],plan['approval']);return 200
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(attempt,range(2)))==[200,409]


def test_stop_tampering_blocks(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp,start=running(tmp_path,monkeypatch)
    plan=stop.preview(pid,issue,p['id']);stop.reserve_stop(pid,issue,p['id'],plan['approval'])
    with SessionLocal() as db:
        db.delete(db.get(r.CandidateStop,p['id']));db.commit()
    assert client.get(path+'/'+p['id']+'/run-result').status_code==409
    with pytest.raises(HTTPException): r.fresh(start)


def test_stop_cleanup_uncertain_still_blocks(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp,start=running(tmp_path,monkeypatch)
    plan=stop.preview(pid,issue,p['id']);stop.reserve_stop(pid,issue,p['id'],plan['approval'])
    result=r.finish(start,dict(state='cleanup_unconfirmed',cleanup_confirmed=False))
    assert result['state']=='cleanup_unconfirmed'
    with SessionLocal() as db:
        with pytest.raises(HTTPException,match='未确认'):r.check_available(db,'0'*64)


@pytest.mark.parametrize('case,expected',[('good','kill_acknowledged'),('absent','not_observed'),('wrong','error'),('duplicate','identity_unverified'),('created','not_running_observed'),('changed','identity_unverified')])
def test_targeted_signal(case,expected):
    start={'run_token':'a'*32,'policy':{'image_id':'sha256:'+'b'*64}};ident='c'*64
    class Docker:
        def __init__(self):self.calls=[];self.lists=0
        def checked(self,args):
            self.calls.append(args)
            if args[0]=='info':return 'linux'
            if args[1]=='ls':
                self.lists+=1
                if case=='absent' or (case=='changed' and self.lists>1):return ''
                return ident+'\n'+'d'*64 if case=='duplicate' else ident
            if args[1]=='inspect':return json.dumps({'Id':ident,'Name':'/udf-r07-'+start['run_token'],'Image':'bad' if case=='wrong' else start['policy']['image_id'],'Config':{'Labels':{'udf.r07.run':start['run_token']}},'State':{'Status':'created' if case=='created' else 'running'}})
            if args[1]=='kill':return ident
            pytest.fail(str(args))
    d=Docker()
    if expected=='error':
        with pytest.raises(ValueError):stop.signal_container(d,start)
    else: assert stop.signal_container(d,start)==expected
    kills=[a for a in d.calls if a[1:2]==['kill']]
    assert kills==([['container','kill','--signal=KILL',ident]] if case=='good' else [])


def test_default_disabled_and_terminal(tmp_path,monkeypatch,allowed):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    monkeypatch.delenv('UDF_ENABLE_R10C_LOCAL_STOP')
    with pytest.raises(ValueError,match='disabled'):stop.preview(pid,issue,p['id'])
    monkeypatch.setenv('UDF_ENABLE_R10C_LOCAL_STOP','1');r.run(pid,issue,p['id'],fp)
    with pytest.raises(HTTPException):stop.preview(pid,issue,p['id'])


def test_cleanup_rejects_wrong_identity(tmp_path,monkeypatch):
    monkeypatch.setattr(r.shutil,'which',lambda x:'/usr/bin/docker')
    d=r.LocalDocker(tmp_path);calls=[]
    def checked(args):
        calls.append(args)
        if args[1]=='ls':return 'c'*64
        if args[1]=='inspect':return json.dumps({'Id':'c'*64,'Name':'unrelated','Image':'wrong','Config':{'Labels':{}}})
        pytest.fail('unrelated container must not be removed')
    monkeypatch.setattr(d,'checked',checked)
    assert not d.cleanup({'run_token':'a'*32,'policy':{'image_id':'sha256:'+'b'*64}},None)
    assert not any(a[1]=='rm' for a in calls)


def test_cli_runtime_lock(monkeypatch,tmp_path):
    import sys
    from app.udf25 import run_candidate_cli as cli
    from app.runtime_lock import exclusive
    db=tmp_path/'udf.db';db.touch()
    monkeypatch.setattr(cli,'DB_PATH',db)
    monkeypatch.setattr(cli,'exclusive',lambda:exclusive(tmp_path))
    monkeypatch.setattr(cli,'run',lambda *args:pytest.fail('must not run while locked'))
    monkeypatch.setattr(sys,'argv',['run','--project','1','--issue','a'*64,'--intent','b'*64,'--claim-fingerprint','c'*64,'--confirm-local-offline'])
    with exclusive(tmp_path):assert cli.main()==2


def test_new_grant_after_confirmed_cleanup(tmp_path,monkeypatch,allowed):
    from test_udf25_r06d import setup_chain
    from test_udf25_r08 import execute
    from test_udf25_authorization import preview,decide
    from test_udf25_r05 import pre,take
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    ap=path+'/workspace-authorization'
    p=preview(ap,root);assert decide(ap,p).status_code==200
    receipt=take(ap,p,pre(ap,p).json()).json()
    start,_=r.reserve(pid,issue,p['id'],receipt['fingerprint'])
    stop.reserve_stop(pid,issue,p['id'],stop.preview(pid,issue,p['id'])['approval'])
    assert r.finish(start,dict(state='exit_zero_unverified',exit_code=0,cleanup_confirmed=True))['state']=='stale'
    p2,d=execute(pid,issue,path,root,monkeypatch,code=1)
    assert p2['id']!=p['id'] and d['manual_diagnosis_candidate']
    with pytest.raises(HTTPException):r.reserve(pid,issue,p['id'],receipt['fingerprint'])


def test_preflight_readonly(monkeypatch):
    from app.udf25 import runner_preflight as pf
    calls=[]
    class Fake:
        def __init__(self,p):pass
        def preflight(self,p):calls.append(p)
    monkeypatch.setattr(pf,'LocalDocker',Fake)
    x=pf.probe('sha256:'+'a'*64)
    assert calls==[{'image_id':'sha256:'+'a'*64}]
    assert x['status']=='linux_engine_and_image_metadata_observed' and not x['actual_isolation_verified'] and not x['authorization_consumed']
    with pytest.raises(ValueError):pf.probe('python:3.12')
    def error(*args):raise ValueError('secret error detail')
    monkeypatch.setattr(Fake,'preflight',error)
    x=pf.probe('sha256:'+'a'*64)
    assert x['status']=='local_engine_or_image_unverified' and 'secret' not in json.dumps(x)

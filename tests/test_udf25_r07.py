"""R07 tests use a Docker control-plane substitute, not actual containers."""
import subprocess
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from fastapi import HTTPException
from local_http import TestClient
from sqlalchemy import delete
from app.main import app
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import isolated_runner as r
from test_udf25_r05 import ready, pre, take, IMAGE
from test_udf25_authorization import preview, decide, client
from test_udf25_r06d import setup_chain, draft, preview as iter_preview, save

@pytest.fixture(autouse=True)
def clean_test_records():
    yield
    # Isolated pytest DB only; production never automatically deletes run history.
    with SessionLocal() as db:
        db.execute(delete(r.CandidateRun));db.execute(delete(AuditLog).where(AuditLog.action.in_([r.START,r.FINISH])));db.commit()

class FakeDocker:
    def __init__(self,directory): self.directory=directory
    def preflight(self,policy): assert policy['image_id']==IMAGE
    def create(self,start,directory):
        assert (directory/'main.py').is_file()
        assert directory.parent==self.directory
        return 'b'*64
    def verify_container(self,start,ident,directory): pass
    def execute(self,ident,timeout):
        assert ident=='b'*64 and timeout==60
        return subprocess.CompletedProcess([],0,'candidate-controlled output','')
    def cleanup(self,start,ident): return True

@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv('UDF_ENABLE_R07_LOCAL_RUNNER','1')
    monkeypatch.setattr(r,'LocalDocker',FakeDocker)


def claimed(tmp_path,monkeypatch):
    pid,issue,path,rev,p=ready(tmp_path,monkeypatch)
    q=pre(path,p).json();res=take(path,p,q);assert res.status_code==200,res.text
    return pid,issue,path,p,res.json()['fingerprint']


def test_run_and_replay_read_only_endpoint(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    url=path+'/'+p['id']+'/run-result'
    assert client.get(url).status_code==404
    assert client.get(url.replace(str(pid),str(pid+10000),1)).status_code==404
    result=r.run(pid,issue,p['id'],fp)
    assert result['state']=='exit_zero_unverified' and result['cleanup_confirmed'] and result['acceptance_allowed'] is False
    assert result['diagnostic_tail_sha256']==r.sha(b'candidate-controlled output')
    assert 'candidate-controlled output' not in json.dumps(result)
    assert client.get(url).json()['result']==result
    assert TestClient(app).get(url).status_code==401
    with pytest.raises(HTTPException,match='已消费'): r.run(pid,issue,p['id'],fp)


def test_default_disabled_and_fingerprint(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    monkeypatch.delenv('UDF_ENABLE_R07_LOCAL_RUNNER')
    with pytest.raises(ValueError,match='disabled'): r.run(pid,issue,p['id'],fp)
    monkeypatch.setenv('UDF_ENABLE_R07_LOCAL_RUNNER','1')
    with pytest.raises(HTTPException): r.run(pid,issue,p['id'],'0'*64)
    assert client.get(path+'/'+p['id']+'/run-result').status_code==404


def test_preflight_failure_does_not_consume(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    def deny(*args): raise ValueError('missing image')
    monkeypatch.setattr(FakeDocker,'preflight',deny)
    with pytest.raises(ValueError,match='missing image'): r.run(pid,issue,p['id'],fp)
    assert client.get(path+'/'+p['id']+'/run-result').status_code==404


def test_reserve_concurrency(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    def attempt(_):
        try: r.reserve(pid,issue,p['id'],fp); return 200
        except HTTPException as e: return e.status_code
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(attempt,range(2)))==[200,409]
    pid2,issue2,_,p2,fp2=claimed(tmp_path,monkeypatch)
    with pytest.raises(HTTPException,match='未确认'): r.run(pid2,issue2,p2['id'],fp2)


def test_revoked_during_run_result_stale(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    original=FakeDocker.execute
    def revoke(self,ident,timeout):
        assert decide(path,p,'revoke').status_code==200
        return original(self,ident,timeout)
    monkeypatch.setattr(FakeDocker,'execute',revoke)
    result=r.run(pid,issue,p['id'],fp)
    assert result['state']=='stale' and result['exit_code']==0 and result['acceptance_allowed'] is False


@pytest.mark.parametrize('error,state',[(subprocess.TimeoutExpired('fake',60),'timeout'),(r.RunnerOutputLimit('too large'),'output_limit')])
def test_timeout_output_cleanup(tmp_path,monkeypatch,enabled,error,state):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    cleaned=[]
    def fail(*args): raise error
    def cleanup(self,start,ident): cleaned.append(ident);return True
    monkeypatch.setattr(FakeDocker,'execute',fail);monkeypatch.setattr(FakeDocker,'cleanup',cleanup)
    result=r.run(pid,issue,p['id'],fp)
    assert result['state']==state and result['cleanup_confirmed'] and cleaned==['b'*64]


def test_create_uncertain_blocks_even_if_cleanup_observed(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    def fail(*args): raise subprocess.TimeoutExpired('create',10)
    monkeypatch.setattr(FakeDocker,'create',fail)
    result=r.run(pid,issue,p['id'],fp)
    assert result['state']=='cleanup_unconfirmed' and not result['cleanup_confirmed']
    pid2,issue2,_,p2,fp2=claimed(tmp_path,monkeypatch)
    with pytest.raises(HTTPException,match='未确认'): r.run(pid2,issue2,p2['id'],fp2)


def test_old_parent_cannot_run(tmp_path,monkeypatch,enabled):
    pid,issue,path,route,root=setup_chain(tmp_path,monkeypatch)
    path_auth=path+'/workspace-authorization';p=preview(path_auth,root);assert decide(path_auth,p).status_code==200
    q=pre(path_auth,p).json();receipt=take(path_auth,p,q).json()
    b=draft(route,root,2);assert save(route,b,iter_preview(route,b)).status_code==200
    with pytest.raises(HTTPException,match='过期候选'): r.run(pid,issue,p['id'],receipt['fingerprint'])


def test_result_tamper_and_deleted_row(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch);r.run(pid,issue,p['id'],fp)
    with SessionLocal() as db:
        row=db.get(r.CandidateRun,p['id']);row.result='{}';db.commit()
    assert client.get(path+'/'+p['id']+'/run-result').status_code==409
    with SessionLocal() as db:
        db.delete(db.get(r.CandidateRun,p['id']));db.commit()
    with pytest.raises(HTTPException,match='历史执行记录缺失'): r.run(pid,issue,p['id'],fp)


def test_docker_command_and_control_plane(tmp_path,monkeypatch):
    # The real command builder is exercised, not the daemon.
    monkeypatch.setattr(r.shutil,'which',lambda name: '/usr/bin/docker')
    monkeypatch.setenv('DOCKER_HOST','tcp://unexpected:2375')
    d=r.LocalDocker(tmp_path);calls=[];state={'container':False}
    start={'run_token':'c'*32,'policy':dict(image_id=IMAGE,uid=65534,gid=65534,memory_mib=512,cpu=1,pids=64,tmpfs_mib=64,argv=['python','-B','-m','pytest','-q','-p','no:cacheprovider'])}
    def control(args,timeout=10):
        calls.append(args)
        if args[0]=='info': output='linux'
        elif args[:2]==['image','inspect']: output=json.dumps({'Id':IMAGE,'Os':'linux','Config':{'Volumes':None}})
        elif args[0]=='create': state['container']=True;output='b'*64
        elif args[:2]==['container','start']: output='output'
        elif args[:2]==['container','inspect']:
            output=json.dumps({'Status':'exited','ExitCode':0,'OOMKilled':False,'Error':''} if '{{json .State}}' in args else {'Id':'b'*64,'Name':'/udf-r07-'+start['run_token'],'Image':IMAGE,'Config':{'Labels':{'udf.r07.run':start['run_token']}}})
        elif args[:2]==['container','ls']: output='b'*64 if state['container'] else ''
        elif args[:2]==['container','rm']: state['container']=False;output='b'*64
        else: pytest.fail(str(args))
        return subprocess.CompletedProcess(args,0,output,'')
    monkeypatch.setattr(d,'call',control)
    assert 'DOCKER_HOST' not in d.env and 'tcp://unexpected:2375' not in d.prefix
    d.preflight(start['policy']); ident=d.create(start,tmp_path/'candidate');assert d.execute(ident,60).returncode==0
    assert d.cleanup(start,ident)
    cmd=calls[2]; assert cmd[0]=='create'
    assert cmd[cmd.index('--entrypoint')+1:] == ['python',IMAGE,'-B','-m','pytest','-q','-p','no:cacheprovider']
    for flag in ('--pull=never','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges:true','--ipc=none','--no-healthcheck','--log-driver=none'): assert flag in cmd
    assert cmd[cmd.index('--user')+1]=='65534:65534' and cmd[cmd.index('--pids-limit')+1]=='64'
    assert cmd[cmd.index('--mount')+1].endswith(',dst=/workspace,readonly')
    assert calls[-2]==['container','rm','--force','b'*64]


def test_docker_declared_volume_rejected(tmp_path,monkeypatch):
    monkeypatch.setattr(r.shutil,'which',lambda name:'/usr/bin/docker');d=r.LocalDocker(tmp_path)
    monkeypatch.setattr(d,'checked',lambda args:'linux' if args[0]=='info' else json.dumps({'Id':IMAGE,'Os':'linux','Config':{'Volumes':{'/data':{}}}}))
    with pytest.raises(ValueError,match='volumes'): d.preflight({'image_id':IMAGE})


def test_daemon_configuration_mismatch_stops_before_start(tmp_path,monkeypatch,enabled):
    pid,issue,path,p,fp=claimed(tmp_path,monkeypatch)
    def deny(*args): raise ValueError('configuration mismatch')
    def forbidden(*args): pytest.fail('must not start container')
    monkeypatch.setattr(FakeDocker,'verify_container',deny);monkeypatch.setattr(FakeDocker,'execute',forbidden)
    result=r.run(pid,issue,p['id'],fp)
    assert result['state']=='infrastructure_error' and result['cleanup_confirmed']


def test_verify_daemon_report_checks_readonly_and_resources(tmp_path,monkeypatch):
    monkeypatch.setattr(r.shutil,'which',lambda name:'/usr/bin/docker');d=r.LocalDocker(tmp_path)
    policy=dict(image_id=IMAGE,uid=65534,gid=65534,memory_mib=512,cpu=1,pids=64,tmpfs_mib=64,argv=['python','-B','-m','pytest','-q','-p','no:cacheprovider'])
    start=dict(policy=policy,run_token='c'*32);ident='b'*64
    cfg=dict(Id=ident,Image=IMAGE,State={'Status':'created'},Name='/udf-r07-'+'c'*32,
        Config=dict(Labels={'udf.r07.run':'c'*32},User='65534:65534',Entrypoint=['python'],Cmd=policy['argv'][1:],WorkingDir='/workspace',Healthcheck={'Test':['NONE']}),
        HostConfig=dict(NetworkMode='none',ReadonlyRootfs=True,Privileged=False,IpcMode='none',Memory=512*1024**2,MemorySwap=512*1024**2,NanoCpus=10**9,PidsLimit=64,CapDrop=['ALL'],SecurityOpt=['no-new-privileges:true'],LogConfig={'Type':'none'},RestartPolicy={'Name':'no'},Tmpfs={'/tmp':'rw,noexec,nosuid,nodev,size=64m,mode=1777'}),
        Mounts=[dict(Type='bind',Destination='/workspace',Source=str(tmp_path.resolve()),RW=False)])
    monkeypatch.setattr(d,'checked',lambda args:json.dumps(cfg));d.verify_container(start,ident,tmp_path)
    cfg['Mounts'][0]['RW']=True
    with pytest.raises(ValueError,match='mount'):d.verify_container(start,ident,tmp_path)
    cfg['Mounts'][0]['RW']=False;cfg['HostConfig']['Memory']=0
    with pytest.raises(ValueError,match='configuration'):d.verify_container(start,ident,tmp_path)

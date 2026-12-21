import json
import subprocess
import pytest
from app import paired_execution as run, paired_workspace as pair
from test_paired_workspace import fixture

IMAGE='sha256:'+'a'*64

def setup(tmp):
    p,h,s=fixture(tmp); dest=tmp/'pair'; token=pair.preview(p,h,s)['fingerprint'];pair.prepare(p,h,s,dest,token)
    args=(p,h,s,dest,token,IMAGE); return args,run.execution_preview(*args)['fingerprint'],tmp/'evidence'


def test_pair_results_bound_and_separate(tmp_path,monkeypatch):
    args,token,out=setup(tmp_path); calls=[]
    def fake(cmd,**kw):
        assert json.loads((out/'report.json').read_text())['status']=='running'
        calls.append((cmd,kw)); return subprocess.CompletedProcess(cmd,1 if len(calls)==1 else 0,'pytest output','')
    monkeypatch.setattr(run,'run_bounded',fake)
    monkeypatch.setattr(run.subprocess,'run',fake)
    result=run.execute(*args,token,out)
    assert result['status']=='reported_pair_complete' and not result['trusted_scoring']
    assert [result['arms'][a]['exit_code'] for a in ('A','B')]==[1,0]
    assert result['arms']['A']['candidate_fingerprint']!=result['arms']['B']['candidate_fingerprint']
    assert calls[0][1]['cwd']==args[3]/'A' and calls[1][1]['cwd']==args[3]/'B'
    assert all('--pull' in c and 'never' in c and IMAGE in c and not k['shell'] for c,k in calls)
    assert json.loads((out/'report.json').read_text())==result
    with pytest.raises(FileExistsError):run.execute(*args,token,out)


def test_modified_candidate_or_approval_blocks_launch(tmp_path,monkeypatch):
    args,token,out=setup(tmp_path)
    monkeypatch.setattr(run,'run_bounded',lambda *a,**k:pytest.fail('must not launch'))
    with pytest.raises(ValueError):run.execute(*args,'0'*64,out)
    with pytest.raises(ValueError):run.execute(*args,token,args[3]/'evidence')
    (args[3]/'B/calc.py').write_text('pass')
    with pytest.raises(ValueError):run.execute(*args,token,out)
    assert not out.exists()


def test_timeout_cleanup_and_stop(tmp_path,monkeypatch):
    args,token,out=setup(tmp_path); calls=[]
    def fake(cmd,**kw):
        calls.append(cmd)
        if cmd[1]=='run':raise subprocess.TimeoutExpired(cmd,180)
        return subprocess.CompletedProcess(cmd,0,'removed','')
    monkeypatch.setattr(run,'run_bounded',fake)
    monkeypatch.setattr(run.subprocess,'run',fake)
    r=run.execute(*args,token,out)
    assert r['status']=='blocked' and set(r['arms'])=={'A'}
    assert calls[1]==['docker','rm','-f',r['arms']['A']['container']]
    assert r['arms']['A']['status']=='timeout'


def test_post_run_tamper_blocks_second_arm(tmp_path,monkeypatch):
    args,token,out=setup(tmp_path)
    def fake(cmd,**kw):
        (args[3]/'A/tests/test_calc.py').write_text('pass')
        return subprocess.CompletedProcess(cmd,0,'fake success','')
    monkeypatch.setattr(run,'run_bounded',fake)
    monkeypatch.setattr(run.subprocess,'run',fake)
    r=run.execute(*args,token,out)
    assert r['status']=='blocked' and set(r['arms'])=={'A'} and r['arms']['A']['status']=='integrity_failed'

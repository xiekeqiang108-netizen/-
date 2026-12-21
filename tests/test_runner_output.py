import subprocess
import sys
import pytest
from app.docker_runner import run_bounded, RunnerOutputLimit
from app import paired_execution as run
from test_paired_execution import setup


def test_real_combined_output_is_bounded(tmp_path):
    result = run_bounded([sys.executable, '-c', 'import sys; print("a"*30000); print("END",file=sys.stderr)'], cwd=tmp_path, timeout=5)
    assert result.returncode == 0 and len(result.stdout.encode()) <= 12000
    assert 'END' in result.stdout


def test_real_overflow_rejected_even_if_child_would_exit_zero(tmp_path):
    with pytest.raises(RunnerOutputLimit):
        run_bounded([sys.executable, '-c', 'import sys; sys.stdout.buffer.write(b"x"*2000000)'],cwd=tmp_path,timeout=5)


def test_real_timeout_keeps_bounded_partial(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired) as err:
        # This synthetic child only uses the standard library. Avoid global site
        # initialization (which can itself exceed the fixed two-second budget).
        # Do not change the production timeout or the expected partial output.
        run_bounded([sys.executable,'-I','-S','-u','-c','import time; print("x"*30000); time.sleep(10)'],cwd=tmp_path,timeout=2)
    assert len(err.value.output.encode()) <= 12000 and 'x' in err.value.output


def test_pair_overflow_blocks_second_arm(tmp_path, monkeypatch):
    args, token, out = setup(tmp_path)
    calls=[]
    def flood(cmd, **kw):
        calls.append(cmd)
        raise RunnerOutputLimit('limit')
    monkeypatch.setattr(run,'run_bounded',flood)
    monkeypatch.setattr(run,'cleanup_test_container',lambda cmd: 'cleanup succeeded')
    result=run.execute(*args,token,out)
    assert len(calls)==1 and result['status']=='blocked'
    assert result['arms']['A']['status']=='output_limit' and not result['trusted_scoring']


def test_api_overflow_invalidates_previous_pass(monkeypatch):
    from app import main as api
    from test_v94 import fixture, client
    pid, _, _, _, base, patch = fixture(monkeypatch)
    created=client.post(base,json=dict(title='Correct',summary='',patch_text=patch('bool(title.strip()) and len(title)<=68')))
    url=f'{base}/{created.json()["id"]}'
    assert client.post(url+'/stage').status_code==200
    assert client.post(url+'/run-tests').json()['test_run']['exit_code']==0
    assert client.get(url+'/quality').json()['eligible']
    def flood(*args,**kwargs):
        raise RunnerOutputLimit('limit')
    monkeypatch.setattr(api,'run_bounded',flood)
    result=client.post(url+'/run-tests')
    assert result.status_code==200,result.text
    assert result.json()['test_run']['exit_code']==125
    assert result.json()['test_run']['status']=='failed'
    assert not client.get(url+'/quality').json()['eligible']
    assert client.post(url+'/decision',json={'approved':True}).status_code==409

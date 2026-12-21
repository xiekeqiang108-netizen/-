import subprocess
from app import main
from test_v22 import client, make_project_and_proposal


def test_timeout_targets_only_own_container(monkeypatch):
    project, proposal, _ = make_project_and_proposal()
    calls=[]
    def fake_run(command, **kwargs):
        calls.append((command,kwargs))
        if command[:2]==['docker','run']:
            raise subprocess.TimeoutExpired(command,kwargs['timeout'],output=b'partial')
        return subprocess.CompletedProcess(command,0,'removed','')
    monkeypatch.setattr(main,'run_bounded',fake_run)
    monkeypatch.setattr(main.subprocess,'run',fake_run)
    r=client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/run-tests")
    assert r.status_code==200,r.text
    assert r.json()['test_run']['exit_code']==124
    command=calls[0][0]; name=command[command.index('--name')+1]
    assert name.startswith('udf-test-')
    assert calls[1][0]==['docker','rm','-f',name]
    assert calls[1][1]['timeout']<=15 and calls[1][1]['shell'] is False
    assert 'cleanup succeeded' in r.json()['test_run']['output']


def test_cleanup_failure_is_not_success(monkeypatch):
    project, proposal, _=make_project_and_proposal()
    def fake_run(command, **kwargs):
        if command[:2]==['docker','run']:
            raise subprocess.TimeoutExpired(command,kwargs['timeout'])
        return subprocess.CompletedProcess(command,1,'','daemon unavailable')
    monkeypatch.setattr(main,'run_bounded',fake_run)
    monkeypatch.setattr(main.subprocess,'run',fake_run)
    r=client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/run-tests")
    assert r.status_code==200,r.text
    assert 'cleanup unconfirmed' in r.json()['test_run']['output']
    assert r.json()['test_run']['status']=='failed'

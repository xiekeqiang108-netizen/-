from pathlib import Path
from uuid import uuid4
import subprocess
from local_http import TestClient
from app import main
from app.v20_models import ExecutionProposal

client = TestClient(main.app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})


def make_project_and_proposal():
    token = uuid4().hex[:8]
    project = client.post('/api/projects', json={
        'name': f'V22 Docker Test {token}',
        'slug': f'v22-docker-{token}',
        'description': 'Docker runner test'
    }).json()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={
        'title': 'test proposal', 'summary': 'test',
        'patch_text': '''diff --git a/test_sample.py b/test_sample.py\nnew file mode 100644\nindex 0000000..e69de29\n--- /dev/null\n+++ b/test_sample.py\n@@ -0,0 +1,2 @@\n+def test_sample():\n+    assert 1 + 1 == 2\n'''
    }).json()
    staged = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/stage")
    assert staged.status_code == 200, staged.text
    return project, proposal, staged.json()


def test_docker_runner_uses_fixed_hardened_command(tmp_path):
    command = main._docker_test_command(tmp_path)
    assert command[0:3] == ['docker', 'run', '--rm']
    assert '--network' in command and command[command.index('--network') + 1] == 'none'
    assert 'mode=1777' in command[command.index('--tmpfs') + 1]
    assert '--read-only' in command
    assert '--cap-drop' in command and command[command.index('--cap-drop') + 1] == 'ALL'
    assert '--security-opt' in command and 'no-new-privileges' in command
    assert '--memory' in command and '512m' in command
    assert '--cpus' in command and '1.0' in command
    assert '--pids-limit' in command and '128' in command
    assert any(str(tmp_path) in arg and arg.endswith(':/workspace:ro') for arg in command)
    assert command[command.index('--entrypoint') + 1] == 'python'
    assert command[-5:] == ['-m', 'pytest', '-q', '-p', 'no:cacheprovider']
    assert 'shell' not in command


def test_docker_runner_records_result_and_does_not_touch_live_project(monkeypatch):
    project, proposal, staged = make_project_and_proposal()
    seen = {}

    def fake_run(command, **kwargs):
        seen['command'] = command
        seen['kwargs'] = kwargs
        return subprocess.CompletedProcess(command, 0, '1 passed in 0.02s', '')

    monkeypatch.setattr(main, 'run_bounded', fake_run)
    response = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/run-tests")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['test_run']['status'] == 'passed'
    assert data['test_run']['exit_code'] == 0
    assert data['network'] == 'disabled'
    assert data['live_project_modified'] is False
    assert seen['kwargs']['shell'] is False
    assert seen['kwargs']['timeout'] == main.DOCKER_TEST_TIMEOUT
    assert '--network' in seen['command']
    assert seen['command'][seen['command'].index('--network') + 1] == 'none'
    live = main.ROOT / 'projects' / project['slug']
    assert not (live / 'test_sample.py').exists()


def test_docker_runner_handles_timeout(monkeypatch):
    project, proposal, staged = make_project_and_proposal()

    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs['timeout'], output='running', stderr='')

    monkeypatch.setattr(main, 'run_bounded', fake_run)
    response = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/run-tests")
    assert response.status_code == 200, response.text
    assert response.json()['test_run']['status'] == 'failed'
    assert response.json()['test_run']['exit_code'] == 124


def test_docker_runner_requires_staging_first():
    project = client.post('/api/projects', json={
        'name': f'V22 No Stage {uuid4().hex[:8]}',
        'slug': f'v22-no-stage-{uuid4().hex[:8]}',
        'description': 'test'
    }).json()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={
        'title': 'not staged', 'summary': '', 'patch_text': '--- a/a.py\n+++ b/a.py\n@@ -0,0 +1 @@\n+pass\n'
    }).json()
    response = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/run-tests")
    assert response.status_code == 409


def test_sandbox_status_has_stable_schema(monkeypatch):
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, '27.4.0', '')
    monkeypatch.setattr(main.subprocess, 'run', fake_run)
    response = client.get('/api/v2/sandbox/status')
    assert response.status_code == 200
    assert response.json()['docker_available'] is True
    assert response.json()['server_version'] == '27.4.0'

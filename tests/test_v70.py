from app import readiness
from test_v20 import client
from pathlib import Path


def test_release_blockers(monkeypatch):
    monkeypatch.setattr(readiness, 'diagnostics', lambda: {'database': {'status': 'failed'}, 'git_on_path': False, 'docker_on_path': False, 'free_disk_bytes': 0})
    monkeypatch.setattr(readiness, 'report', lambda db: {'steps': [{'id': 1}]})
    result = client.get('/api/v60/readiness').json()
    assert result['production_ready'] is False
    assert {'database_integrity', 'git_missing', 'docker_missing', 'low_disk_space', 'interrupted_work'} <= set(result['blockers'])
    assert result['release'] == Path('VERSION').read_text().strip()


def test_windows_test_script_fails_closed():
    script = Path('scripts/test.ps1').read_text()
    assert 'python.exe scripts/test_supervisor.py' in script
    assert "if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }" in script
    assert 'Activate.ps1' not in script

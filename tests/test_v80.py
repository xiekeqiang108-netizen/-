from pathlib import Path
from app import diagnostics, readiness
from test_v20 import client


def test_release_identity_and_pending_acceptance():
    version = Path('VERSION').read_text().strip()
    assert client.get('/api/health').json()['version'] == version
    result = client.get('/api/v60/readiness').json()
    assert result['release'] == version
    assert result['production_ready'] is False
    assert {'browser_acceptance', 'historical_database_upgrade', 'multi_user_isolation', 'full_suite_exit_stability'} <= set(result['blockers'])
    assert f'UDF {version.rsplit(".", 1)[0]}' in Path('app/static/workbench.html').read_text()
    assert '/api/v78/resources' in Path('app/static/workbench.html').read_text()


def test_diagnostic_connection_closed(monkeypatch, tmp_path):
    path = tmp_path/'test.db'
    path.touch()
    class Connection:
        closed = False
        def execute(self, sql): return self
        def fetchall(self): return [('ok',)]
        def fetchone(self): return (1,)
        def close(self): self.closed = True
    connection = Connection()
    monkeypatch.setattr(diagnostics.sqlite3, 'connect', lambda *a, **k: connection)
    assert diagnostics.inspect_database(path)['status'] == 'ok'
    assert connection.closed

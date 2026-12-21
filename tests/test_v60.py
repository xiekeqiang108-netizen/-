import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from local_http import TestClient
from app.main import app
from test_v20 import client


def test_readiness_is_authenticated_and_not_production():
    assert TestClient(app).get('/api/v60/readiness').status_code == 401
    r = client.get('/api/v60/readiness')
    assert r.status_code == 200
    data = r.json()
    assert data['production_ready'] is False
    assert data['diagnostics']['database']['status'] == 'ok'
    assert 'windows_acceptance' in data['blockers']
    assert data['release'] == client.get('/api/health').json()['version']


def test_legacy_task_migration_twice(tmp_path):
    data = tmp_path / 'data'; data.mkdir()
    path = data / 'udf.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT)')
        db.execute("INSERT INTO tasks VALUES (1, 'legacy task')")
    env = dict(os.environ, UDF_RUNTIME_ROOT=str(tmp_path))
    for _ in range(2):
        subprocess.run([sys.executable, '-c', 'from app.migrations import run_forward_migrations; run_forward_migrations()'], cwd=Path(__file__).resolve().parents[1], env=env, check=True, timeout=30)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT id,title,module_id,priority FROM tasks').fetchall() == [(1,'legacy task',None,'medium')]
        assert db.execute('PRAGMA quick_check').fetchone() == ('ok',)

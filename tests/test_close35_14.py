import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from app import project_recovery as r
from app.runtime_lock import exclusive


def simulate(root, committed=True, action='project.created'):
    (root / 'data').mkdir()
    db = sqlite3.connect(root / 'data/udf.db')
    db.executescript('CREATE TABLE projects(id INTEGER,slug TEXT,name TEXT,description TEXT);'
                     'CREATE TABLE audit_logs(id INTEGER,action TEXT,target TEXT,detail TEXT);')
    if committed:
        db.execute("INSERT INTO projects VALUES(1,'demo','项目','说明')")
        db.execute("INSERT INTO audit_logs VALUES(2,?,'demo','project=1')", (action,))
        db.commit()
    db.close()
    desc = dict(zip(r.ACTIONS, ['说明', 'Cloned from original.', 'Imported from a UDF template.']))[action]
    marker = r.begin(root, SimpleNamespace(slug='demo', name='项目', id=1),
                     SimpleNamespace(id=2, action=action), desc)
    return marker.name, root / 'projects/demo'


@pytest.mark.parametrize('action', r.ACTIONS)
def test_restore_only_missing(tmp_path, action):
    ident, path = simulate(tmp_path, action=action)
    readme = path / 'README.md'
    expected = readme.read_bytes()
    readme.unlink()
    db = tmp_path / 'data/udf.db'
    old = db.read_bytes()
    p = r.preview(tmp_path, ident)
    assert p['missing'] == ['README.md'] and not readme.exists()
    assert r.recover(tmp_path, ident, p['approval'])['action'] == 'verify_committed'
    assert db.read_bytes() == old and readme.read_bytes() == expected
    assert not r.pending(tmp_path)
    with pytest.raises(FileNotFoundError):
        r.recover(tmp_path, ident, p['approval'])


def test_preserve_uncommitted(tmp_path):
    ident, path = simulate(tmp_path, False)
    (path / 'README.md').unlink()
    p = r.preview(tmp_path, ident)
    assert p['action'] == 'quarantine'
    assert r.recover(tmp_path, ident, p['approval'])['saved']
    assert not path.exists()
    saved = tmp_path / '.udf-create' / (ident + '.saved')
    assert (saved / 'project_config.json').read_bytes() == r.CONFIG
    assert list(saved.parent.glob('*.json'))


@pytest.mark.parametrize('case', ['extra', 'edit', 'link', 'marker', 'audit', 'approval', 'stale', 'directory'])
def test_conflict_blocks_apply(tmp_path, case):
    ident, path = simulate(tmp_path)
    p = r.preview(tmp_path, ident)
    marker = tmp_path / '.udf-create/pending' / ident
    f = path / 'README.md'
    if case == 'extra':
        (path / 'notes.txt').write_text('keep')
    elif case == 'edit':
        f.write_text('changed')
    elif case == 'link':
        os.link(f, tmp_path / 'outside')
    elif case == 'marker':
        marker.write_bytes(b'{')
    elif case == 'audit':
        db = sqlite3.connect(tmp_path / 'data/udf.db')
        db.execute('DELETE FROM audit_logs')
        db.commit()
        db.close()
    elif case == 'approval':
        p['approval'] = 'wrong'
    elif case == 'stale':
        f.unlink()
    else:
        path.rename(tmp_path / 'old')
        path.mkdir()
    with pytest.raises(ValueError):
        r.recover(tmp_path, ident, p['approval'])
    assert marker.exists() and path.exists()


def test_startup_stops_before_backup(tmp_path, monkeypatch):
    from app import serve
    simulate(tmp_path)
    monkeypatch.setenv('UDF_RUNTIME_ROOT', str(tmp_path))
    monkeypatch.setattr(serve, 'port_available', lambda: True)
    monkeypatch.setattr(serve, 'backup_before_start', lambda _: pytest.fail('unexpected startup'))
    assert serve.main() == 2


def test_cli_runtime_lock(tmp_path, monkeypatch):
    simulate(tmp_path)
    monkeypatch.setenv('UDF_RUNTIME_ROOT', str(tmp_path))
    monkeypatch.setattr(sys, 'argv', ['project_recovery'])
    with exclusive(tmp_path):
        assert r.main() == 2


@pytest.mark.parametrize('event_name,action', [('before_commit', 'quarantine'), ('after_commit', 'verify_committed')])
def test_abrupt_exit(tmp_path, event_name, action):
    script = """
import os,sys
from sqlalchemy import event
from app.db import Base, SessionLocal, engine, ROOT
from app.models import Project
from app.project_writes import insert_project, finish_project
Base.metadata.create_all(engine)
with SessionLocal() as db:
    event.listen(db, sys.argv[1], lambda session: os._exit(73))
    obj = Project(name='example', slug='demo', description='info')
    insert_project(db,obj)
    finish_project(db,ROOT,obj,'project.created','info')
"""
    result = subprocess.run([sys.executable, '-c', script, event_name],
                            cwd=Path(__file__).resolve().parents[1],
                            env=dict(os.environ, UDF_RUNTIME_ROOT=str(tmp_path)), timeout=30)
    assert result.returncode == 73
    ident, = r.pending(tmp_path)
    p = r.preview(tmp_path, ident)
    assert p['action'] == action
    r.recover(tmp_path, ident, p['approval'])
    assert (tmp_path / 'projects/demo').exists() == (action == 'verify_committed')
    r.guard(tmp_path)

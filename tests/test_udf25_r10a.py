import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from app import startup_preflight as preflight
from app import serve
from app.runtime_lock import exclusive


def make_database(root):
    path = root/'data'/'udf.db'
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE sample (value TEXT)')
        db.execute('INSERT INTO sample VALUES (?)', ('original',))
        db.commit()
    return path


def test_dependency_range_and_missing(tmp_path, monkeypatch):
    req = tmp_path/'requirements.txt'
    req.write_text('fastapi>=0.115,<1\npytest>=8,<9\nabsent-package>=1\n')
    def version(name):
        if name=='absent-package':
            raise preflight.metadata.PackageNotFoundError(name)
        return {'fastapi':'0.120','pytest':'9.0.2'}[name]
    monkeypatch.setattr(preflight.metadata,'version',version)
    assert [r['status'] for r in preflight.dependency_report(req)] == ['ok','version_mismatch','missing']


def test_offline_report_has_no_secret_or_db_creation(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','private-api-value')
    monkeypatch.setenv('UDF_OWNER_TOKEN','secret-owner-value'*3)
    monkeypatch.setattr(preflight,'port_available',lambda:True)
    report = preflight.inspect_environment(tmp_path)
    assert report['checks']['database']=='new'
    assert report['checks']['owner_password_configured'] and report['checks']['openai_key_configured']
    assert not report['production_ready']
    text = json.dumps(report)
    assert 'private-api-value' not in text and 'secret-owner-value' not in text
    assert list(tmp_path.iterdir())==[]


def test_backup_verified_and_source_unchanged(tmp_path):
    source = make_database(tmp_path)
    before = source.read_bytes()
    with exclusive(tmp_path):
        folder = preflight.backup_before_start(tmp_path)
    assert source.read_bytes()==before
    snapshot=folder/'udf.db'
    manifest=json.loads((folder/'manifest.json').read_text())
    assert manifest['sha256']==hashlib.sha256(snapshot.read_bytes()).hexdigest()
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute('SELECT value FROM sample').fetchone()==('original',)
    with exclusive(tmp_path):
        assert preflight.backup_before_start(tmp_path)!=folder


def test_new_and_corrupt_database_do_not_create_backup(tmp_path):
    assert preflight.backup_before_start(tmp_path) is None
    source=tmp_path/'data'/'udf.db'
    source.parent.mkdir()
    source.write_bytes(b'bad database')
    with pytest.raises(RuntimeError): preflight.backup_before_start(tmp_path)
    assert not (tmp_path/'backups').exists()
    assert source.read_bytes()==b'bad database'


def test_sidecars_block_without_deletion(tmp_path):
    source=make_database(tmp_path)
    sidecar=Path(str(source)+'-wal')
    sidecar.write_bytes(b'untouched')
    assert preflight.database_state(tmp_path)=='sidecars_present'
    with pytest.raises(RuntimeError): preflight.backup_before_start(tmp_path)
    assert sidecar.read_bytes()==b'untouched'


def test_symlink_database_refused(tmp_path):
    src=make_database(tmp_path)
    target=tmp_path/'original.db'
    src.rename(target)
    try: src.symlink_to(target)
    except OSError: pytest.skip('symlink requires OS permission')
    with pytest.raises(ValueError): preflight.backup_before_start(tmp_path)
    assert target.is_file()


def test_serve_rejects_no_password_and_busy_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv('UDF_RUNTIME_ROOT',str(tmp_path))
    monkeypatch.delenv('UDF_OWNER_TOKEN',raising=False)
    assert serve.main()==2
    assert list(tmp_path.iterdir())==[]
    monkeypatch.setenv('UDF_OWNER_TOKEN','x'*32)
    with exclusive(tmp_path):
        assert serve.main()==2
    assert not (tmp_path/'data').exists()


def test_serve_snapshot_precedes_application_import(tmp_path, monkeypatch):
    source=make_database(tmp_path)
    monkeypatch.setenv('UDF_RUNTIME_ROOT',str(tmp_path))
    monkeypatch.setenv('UDF_OWNER_TOKEN','x'*32)
    monkeypatch.setattr(serve,'port_available',lambda:True)
    fake=SimpleNamespace(app=object())
    monkeypatch.setitem(sys.modules,'app.main',fake)
    import app
    monkeypatch.setattr(app,'main',fake,raising=False)
    import uvicorn
    called=[]
    def run(application, **kwargs):
        assert application is fake.app
        assert kwargs==dict(host='127.0.0.1',port=8000,workers=1,proxy_headers=False)
        assert len(list((tmp_path/'backups').glob('*/manifest.json')))==1
        with pytest.raises(serve.RuntimeBusy):
            with exclusive(tmp_path): pass
        called.append(True)
    monkeypatch.setattr(uvicorn,'run',run)
    assert serve.main()==0 and called


def test_serve_rejects_busy_port_without_snapshot(tmp_path, monkeypatch):
    make_database(tmp_path)
    monkeypatch.setenv('UDF_RUNTIME_ROOT',str(tmp_path))
    monkeypatch.setenv('UDF_OWNER_TOKEN','x'*32)
    monkeypatch.setattr(serve,'port_available',lambda:False)
    assert serve.main()==2
    assert not (tmp_path/'backups').exists()


def test_windows_launchers_use_protected_entry():
    root=preflight.SOURCE
    bat=(root/'启动UDF.bat').read_text()
    start=(root/'scripts/start.ps1').read_text()
    install=(root/'scripts/install.ps1').read_text()
    assert 'scripts\\start.ps1' in bat and 'uvicorn' not in bat
    assert 'app.startup_preflight --strict' in start and '-m app.serve' in start
    assert '--install --strict' in install and 'py -3.12 -m venv' in install


def test_install_holds_lock_and_checks_dependencies(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.sys, 'version_info', (3,12,0))
    monkeypatch.setattr(preflight,'port_available',lambda:True)
    calls=[]
    def run(args, **kwargs):
        with pytest.raises(serve.RuntimeBusy):
            with exclusive(tmp_path): pass
        assert kwargs['check']
        calls.append(args[1:])
    monkeypatch.setattr(preflight.subprocess,'run',run)
    preflight.install_dependencies(tmp_path)
    assert calls==[['-m','pip','install','-r',str(preflight.SOURCE/'requirements.txt')],['-m','pip','check']]
    with exclusive(tmp_path):
        with pytest.raises(serve.RuntimeBusy): preflight.install_dependencies(tmp_path)
    assert len(calls)==2


def test_install_rejects_wrong_python_or_busy_port(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.sys, 'version_info', (3,13,0))
    monkeypatch.setattr(preflight.subprocess,'run',lambda *a,**k:pytest.fail('pip must not be called'))
    with pytest.raises(RuntimeError): preflight.install_dependencies(tmp_path)
    monkeypatch.setattr(preflight.sys, 'version_info', (3,12,0))
    monkeypatch.setattr(preflight,'port_available',lambda:False)
    with pytest.raises(RuntimeError): preflight.install_dependencies(tmp_path)

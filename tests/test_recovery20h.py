from contextlib import closing
import hashlib
import json
import sqlite3
from pathlib import Path
import pytest
from app import db_migration, db_restore19, services, startup_preflight as pre
from app.preflight_zh import translate


PLAN = [dict(table='orders',column='note',type='TEXT')]


@pytest.fixture
def source(tmp_path,monkeypatch):
    p=tmp_path/'data'/'udf.db'
    p.parent.mkdir()
    b=tmp_path/'backups'
    b.mkdir()
    monkeypatch.setattr(services,'BACKUP_DIR',b)
    monkeypatch.setattr(services,'DB_PATH',p)
    with closing(sqlite3.connect(p)) as db:
        db.executescript("CREATE TABLE stores(id INTEGER PRIMARY KEY); CREATE TABLE orders(store REFERENCES stores(id), cents INTEGER); INSERT INTO stores VALUES(1); INSERT INTO orders VALUES(1,235);")
    return p


def test_startup_migrate_restore(source,tmp_path):
    original=source.read_bytes()
    directory=pre.backup_before_start(tmp_path)
    manifest=json.loads((directory/'manifest.json').read_text())
    assert manifest['source_sha256']==hashlib.sha256(original).hexdigest()
    copy=directory/'udf.db'
    a=db_migration.rehearse(copy,PLAN)
    b=db_restore19.rehearse(copy)
    assert manifest['sha256']==a['source_sha256']==b['source_sha256']
    assert a['before_sha256']==b['logical_sha256']!=a['after_sha256']
    assert source.read_bytes()==original


def test_rollback_after_first_step(source):
    before=source.read_bytes()
    with pytest.raises(sqlite3.OperationalError,match='duplicate column'):
        db_migration.rehearse(source,PLAN+PLAN)
    assert source.read_bytes()==before


@pytest.mark.parametrize('suffix',['-wal','-shm','-journal'])
def test_incomplete_set(source,suffix,tmp_path):
    saved=services.create_backup()
    for p in (saved,source):
        side=Path(str(p)+suffix)
        side.touch()
        with pytest.raises(ValueError,match='sidecars'): db_migration.rehearse(p,PLAN)
        with pytest.raises(ValueError,match='sidecars'): services.restore_backup(saved.name)
        side.unlink()


def test_bad_reference(source,tmp_path):
    saved=services.create_backup()
    before=source.read_bytes()
    for p in (saved,source):
        with closing(sqlite3.connect(p)) as db,db:
            db.execute('INSERT INTO orders VALUES(9,3)')
        if p==saved:
            with pytest.raises(ValueError,match='Foreign key'): services.restore_backup(saved.name)
            assert source.read_bytes()==before
    assert pre.database_state(tmp_path)=='foreign_key_error'
    assert '外键' in translate(pre.inspect_environment(tmp_path))['数据库提示']
    with pytest.raises(RuntimeError): services.create_backup()
    assert list(services.BACKUP_DIR.glob('udf_*.db'))==[saved]


def test_hardlink(source,tmp_path):
    (tmp_path/'alias').hardlink_to(source)
    assert pre.database_state(tmp_path)=='hardlinked'
    with pytest.raises(ValueError): db_migration.rehearse(source,PLAN)
    with pytest.raises(ValueError): db_restore19.rehearse(source)


def test_no_source_creation(source):
    source.unlink()
    with pytest.raises(ValueError): services.create_backup()
    assert not source.exists()


def test_wal_mode_no_new_sidecars(source,tmp_path):
    with closing(sqlite3.connect(source)) as db:
        assert db.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',)
    assert pre.database_state(tmp_path)=='ok'
    db_migration.rehearse(source,PLAN)
    db_restore19.rehearse(source)
    assert list(source.parent.iterdir())==[source]


def test_empty_schema_does_not_erase_live(source):
    saved=services.BACKUP_DIR/'udf_20260101_000000.db'
    with closing(sqlite3.connect(saved)) as db:
        db.execute('VACUUM')
    before=source.read_bytes()
    with pytest.raises(ValueError,match='no application tables'): services.restore_backup(saved.name)
    assert source.read_bytes()==before

"""Real SQLite rehearsal on synthetic historical UDF copies; no service starts."""
from contextlib import closing
import json
import sqlite3
import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, ForeignKey
from app.schema_guard import initialize_schema
from app.historical_rehearsal import migrate_copy, rehearse, sha


def historical(tmp_path):
    root=tmp_path/'historical'; root.mkdir(); migrate_copy(root)
    path=root/'data'/'udf.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO projects(id,name,slug,description,status,created_at) VALUES(1,'synthetic','synthetic','','active','2025-01-01')")
        db.execute("INSERT INTO tasks(id,project_id,code,title,description,status,priority,created_at) VALUES(1,1,'T','old','','todo','medium','2025-01-01')")
        # Represent a supported older tasks schema using current real metadata
        # with one historical additive column removed; not a genuine old release.
        db.execute('ALTER TABLE tasks DROP COLUMN priority')
    return path


def test_rehearsal_actual_startup_restore_and_repeat(tmp_path):
    path=historical(tmp_path); before=sha(path); dest=tmp_path/'report'
    r=rehearse(path,dest)
    assert r['state']=='rehearsed', r['constraint_gaps']
    assert r['source_unchanged'] and r['restore_verified'] and r['repeat_unchanged']
    assert r['original_data_preserved'] and r['original_objects_preserved'] and not r['production_applied']
    assert sha(path)==before and r['source_sha256']==before
    assert json.loads((dest/'report.json').read_text())==r
    with closing(sqlite3.connect(dest/'trial/data/udf.db')) as db:
        assert db.execute('SELECT title,priority FROM tasks').fetchall()==[('old','medium')]
    with closing(sqlite3.connect(dest/'restored.db')) as db:
        assert 'priority' not in [x[1] for x in db.execute('PRAGMA table_info(tasks)')]
    with pytest.raises(ValueError,match='Destination'):
        rehearse(path,dest)
    assert sha(path)==before


def test_missing_fk_and_index_not_accepted(tmp_path):
    path=tmp_path/'legacy.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE tasks (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, code VARCHAR(40) NOT NULL, title VARCHAR(200) NOT NULL, description TEXT NOT NULL, status VARCHAR(30) NOT NULL, created_at DATETIME NOT NULL)')
    r=rehearse(path,tmp_path/'report')
    assert r['state']=='manual_review_required'
    assert any(x['table']=='tasks' and x['missing_foreign_keys'] and x['missing_indexes'] for x in r['constraint_gaps'])
    assert r['source_unchanged'] and r['restore_verified']


def test_bad_schema_keeps_source_and_failure_report(tmp_path):
    path=tmp_path/'bad.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE projects (id INTEGER PRIMARY KEY)')
    before=sha(path); dest=tmp_path/'report'
    with pytest.raises(RuntimeError,match='Schema initialization'):
        rehearse(path,dest)
    report=json.loads((dest/'report.json').read_text())
    assert report['state']=='failed' and report['source_unchanged'] and sha(path)==before
    assert (dest/'before.db').is_file()


def test_sidecar_blocks_before_creating_destination(tmp_path):
    path=historical(tmp_path); wal=path.with_name(path.name+'-wal'); wal.write_bytes(b'preserve')
    with pytest.raises(ValueError,match='sidecars'):
        rehearse(path,tmp_path/'report')
    assert wal.read_bytes()==b'preserve' and not (tmp_path/'report').exists()


@pytest.mark.parametrize('declared,match',[('INTEGER NOT NULL','type affinity'),('TEXT','NOT NULL')])
def test_incompatible_type_or_nullable_blocks_before_ddl(tmp_path,declared,match):
    path=tmp_path/'bad.db'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f'CREATE TABLE items(id INTEGER PRIMARY KEY, value {declared})')
    before=sha(path); engine=create_engine('sqlite:///'+str(path)); metadata=MetaData()
    Table('items',metadata,Column('id',Integer,primary_key=True),Column('value',String,nullable=False))
    Table('new_table',metadata,Column('id',Integer,primary_key=True))
    try:
        with pytest.raises(RuntimeError,match=match): initialize_schema(engine,metadata,lambda c:None)
    finally: engine.dispose()
    assert sha(path)==before


def test_fk_violation_rolls_back_new_ddl(tmp_path):
    path=tmp_path/'bad.db'; engine=create_engine('sqlite:///'+str(path)); metadata=MetaData()
    Table('parent',metadata,Column('id',Integer,primary_key=True))
    Table('child',metadata,Column('id',Integer,primary_key=True),Column('parent_id',Integer,ForeignKey('parent.id')))
    try:
        with pytest.raises(RuntimeError,match='foreign key check'):
            initialize_schema(engine,metadata,lambda c:c.exec_driver_sql('INSERT INTO child VALUES(1,123)'))
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()==[]
    finally: engine.dispose()

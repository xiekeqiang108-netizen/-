import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, inspect
from app.schema_guard import check_schema, initialize_schema
from app.interruption import offline_report
from app.db import Base
from app.main import app

ROOT = Path(__file__).resolve().parents[1]


def fixture_db(tmp_path, statements):
    path = tmp_path/'data'/'udf.db'
    path.parent.mkdir()
    with sqlite3.connect(path) as db:
        for s in statements:
            db.execute(s)
    return path


def test_missing_columns_stops_before_creating_other_tables(tmp_path):
    p = fixture_db(tmp_path, ['CREATE TABLE projects (id INTEGER PRIMARY KEY)'])
    before = p.read_bytes()
    env = dict(os.environ,UDF_RUNTIME_ROOT=str(tmp_path))
    result = subprocess.run([sys.executable,'-c','import app.main'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode and 'projects: missing columns' in result.stderr
    assert p.read_bytes() == before


def test_wrong_primary_key(tmp_path):
    e = create_engine('sqlite:///'+str(tmp_path/'test.db'))
    m = MetaData(); Table('items',m,Column('id',Integer,primary_key=True),Column('title',String))
    with e.begin() as c:
        c.exec_driver_sql('CREATE TABLE items (id INTEGER, title TEXT PRIMARY KEY)')
        with pytest.raises(RuntimeError,match='primary key'): check_schema(c,m)
    e.dispose()


def test_view_conflict(tmp_path):
    e=create_engine('sqlite:///'+str(tmp_path/'test.db'));m=MetaData();Table('items',m,Column('id',Integer,primary_key=True))
    with e.begin() as c:
        c.exec_driver_sql('CREATE VIEW items AS SELECT 1 AS id')
        with pytest.raises(RuntimeError,match='view conflicts'): check_schema(c,m)
    e.dispose()


def test_additive_legacy_tasks_and_repeat(tmp_path):
    p=fixture_db(tmp_path,['CREATE TABLE tasks (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, code VARCHAR(40) NOT NULL, title VARCHAR(200) NOT NULL, description TEXT NOT NULL, status VARCHAR(30) NOT NULL, created_at DATETIME NOT NULL)',"INSERT INTO tasks VALUES(1,1,'T','old','','todo','2025-01-01')"])
    env=dict(os.environ,UDF_RUNTIME_ROOT=str(tmp_path))
    for _ in range(2):
        subprocess.run([sys.executable,'-c','import app.main'],cwd=ROOT,env=env,check=True,timeout=30,capture_output=True)
    with sqlite3.connect(p) as db:
        assert db.execute('SELECT title,module_id,priority FROM tasks').fetchone()==('old',None,'medium')
        assert db.execute('PRAGMA quick_check').fetchone()==('ok',)


def test_new_schema_initializes(tmp_path):
    e=create_engine('sqlite:///'+str(tmp_path/'test.db'))
    initialize_schema(e,Base.metadata,lambda conn:None)
    with e.connect() as c:
        check_schema(c,Base.metadata,allow_additive=False)
        assert set(Base.metadata.tables)<=set(inspect(c).get_table_names())
    e.dispose()


def test_offline_cli_does_not_import_app_or_change_db(tmp_path):
    p=fixture_db(tmp_path,['CREATE TABLE repair_model_attempts_r06c (id TEXT, project_id INTEGER, state TEXT)',"INSERT INTO repair_model_attempts_r06c VALUES('attempt',9,'reserved')"])
    before=hashlib.sha256(p.read_bytes()).hexdigest()
    env=dict(os.environ,UDF_RUNTIME_ROOT=str(tmp_path))
    out=subprocess.check_output([sys.executable,'-m','app.interruption'],cwd=ROOT,env=env,text=True,timeout=30)
    assert json.loads(out)['repair_model']==[{'id':'attempt','project_id':9}]
    assert hashlib.sha256(p.read_bytes()).hexdigest()==before
    assert not (tmp_path/'backups').exists()


def test_offline_new_database_not_created(tmp_path):
    with pytest.raises(RuntimeError): offline_report(tmp_path)
    assert list(tmp_path.iterdir())==[]


def test_unknown_and_finished_states(tmp_path):
    p=fixture_db(tmp_path,['CREATE TABLE new_project_test_r11e (id TEXT, project_id INTEGER, events TEXT)', 'CREATE TABLE candidate_runs_r07 (intent_id TEXT, project_id INTEGER, state TEXT)', "INSERT INTO candidate_runs_r07 VALUES('run',1,'cleanup_unconfirmed')", "INSERT INTO candidate_runs_r07 VALUES('clean',1,'exit_zero_unverified')"])
    def ev(*names): return [{'event':n} for n in names]
    prefix=ev('preview','approved','started')
    with sqlite3.connect(p) as db:
        for ident, events in [('running',prefix),('stop',prefix+ev('stop_requested')),('unknown',prefix+[{'event':'finished','result':{'state':'cleanup_unconfirmed','cleanup_confirmed':False}}]),('clean',prefix+[{'event':'finished','result':{'state':'exit_zero_unverified','cleanup_confirmed':True}}]),('bad',None)]:
            db.execute('INSERT INTO new_project_test_r11e VALUES(?,?,?)',(ident,1,json.dumps(events)))
    r=offline_report(tmp_path)
    assert {x['id']:x['status'] for x in r['cumulative_tests']}=={'running':'started','stop':'stop_requested','unknown':'cleanup_unconfirmed','bad':'record_unreadable'}
    assert r['candidate_runs']==[{'intent_id':'run','project_id':1}]


def test_routes_no_exact_method_path_duplicate():
    pairs=[(method,r.path) for r in app.routes for method in (getattr(r,'methods',None) or [])]
    assert len(pairs)==len(set(pairs))

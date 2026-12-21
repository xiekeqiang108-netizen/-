"""D01 regression: actual SQLite transactional DDL and repeatable migration."""
import sqlite3
import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String
from app.schema_guard import initialize_schema
from app.migrations import run_forward_migrations


def schema(tmp_path):
    path = tmp_path / 'historical.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT)')
        db.execute("INSERT INTO tasks VALUES (1, 'old')")
    engine = create_engine('sqlite:///' + str(path))
    metadata = MetaData()
    Table('tasks', metadata, Column('id', Integer, primary_key=True),
          Column('title', String), Column('module_id', Integer), Column('priority', String))
    Table('project_modules', metadata, Column('id', Integer, primary_key=True))
    return path, engine, metadata


def inventory(path):
    with sqlite3.connect(path) as db:
        return list(db.iterdump())


def test_rollback_after_first_alter(tmp_path):
    path, engine, metadata = schema(tmp_path)
    before = inventory(path)
    def interrupted(conn):
        conn.exec_driver_sql('ALTER TABLE tasks ADD COLUMN module_id INTEGER')
        raise RuntimeError('simulated failure between alterations')
    try:
        with pytest.raises(RuntimeError, match='simulated failure'):
            initialize_schema(engine, metadata, interrupted)
        assert inventory(path) == before
        assert path.is_file()
        initialize_schema(engine, metadata, run_forward_migrations)
        with sqlite3.connect(path) as db:
            assert db.execute('SELECT id,title,module_id,priority FROM tasks').fetchall() == [(1,'old',None,'medium')]
            assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        successful = inventory(path)
        initialize_schema(engine, metadata, run_forward_migrations)
        assert inventory(path) == successful
    finally:
        engine.dispose()


def test_final_verification_failure_rolls_back_all_ddl(tmp_path):
    path, engine, metadata = schema(tmp_path)
    before = inventory(path)
    try:
        with pytest.raises(RuntimeError, match='missing columns'):
            initialize_schema(engine, metadata, lambda conn: None)
        assert inventory(path) == before
    finally:
        engine.dispose()

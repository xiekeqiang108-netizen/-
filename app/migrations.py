"""Explicit local SQLite forward migrations; no unknown-schema repair."""
from sqlalchemy import inspect, text
from .db import engine


def run_forward_migrations(connection=None):
    # Standalone historical migration entry point remains supported. Startup
    # passes its existing transaction so DDL and the final checks are atomic.
    if connection is None:
        with engine.begin() as conn:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            run_forward_migrations(conn)
        return
    inspector = inspect(connection)
    if 'tasks' not in inspector.get_table_names():
        return
    columns = {c['name'] for c in inspector.get_columns('tasks')}
    if 'module_id' not in columns:
        connection.execute(text('ALTER TABLE tasks ADD COLUMN module_id INTEGER NULL REFERENCES project_modules(id)'))
    if 'priority' not in columns:
        connection.execute(text("ALTER TABLE tasks ADD COLUMN priority VARCHAR(20) NOT NULL DEFAULT 'medium'"))

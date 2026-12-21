"""Offline SQLite migration rehearsal. Never writes the source database."""
import argparse
from .offline_source import isolated
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,62}', value) or value.lower().startswith('sqlite_'):
        raise ValueError('Invalid identifier')
    return '"' + value + '"'


def statements(plan):
    if not isinstance(plan, list) or not 1 <= len(plan) <= 50:
        raise ValueError('Expected 1-50 operations')
    result = []
    for op in plan:
        if not isinstance(op, dict) or set(op) != {'table', 'column', 'type'}:
            raise ValueError('Only additive nullable columns supported')
        if op['type'] not in ('TEXT', 'INTEGER', 'REAL', 'BLOB'):
            raise ValueError('Unsupported type')
        result.append(f"ALTER TABLE {identifier(op['table'])} ADD COLUMN {identifier(op['column'])} {op['type']}")
    return result


def digest(db):
    h = hashlib.sha256()
    for line in db.iterdump():
        h.update(line.encode('utf-8') + b'\n')
    return h.hexdigest()


def check(db):
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise ValueError('Integrity check failed')
    if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
        raise ValueError('Foreign key check failed')


def rehearse(source, plan):
    sql = statements(plan)
    with isolated(source) as (source, original), TemporaryDirectory(prefix='udf-migration-') as temp:
        snapshot = Path(temp) / 'snapshot.db'
        trial = Path(temp) / 'trial.db'
        from contextlib import closing
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src, closing(sqlite3.connect(snapshot)) as base, closing(sqlite3.connect(trial)) as db:
            src.backup(base)
            check(base)
            before = digest(base)
            base.backup(db)
            db.execute('PRAGMA foreign_keys=ON')
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    for statement in sql:
                        db.execute(statement)
                    check(db)
            except (sqlite3.Error, ValueError):
                check(db)
                if db.in_transaction or digest(db) != before:
                    raise RuntimeError('Migration rollback mismatch')
                raise
            after = digest(db)
            # Rehearse restoration from the unchanged snapshot.
            base.backup(db)
            check(db)
            if digest(db) != before:
                raise ValueError('Restore verification failed')
    return {'status': 'rehearsed', 'source_sha256': original, 'plan_sha256': hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest(), 'before_sha256': before, 'after_sha256': after, 'restore_verified': True, 'production_applied': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    parser.add_argument('plan')
    args = parser.parse_args()
    from .runtime_lock import exclusive
    with exclusive():
        print(json.dumps(rehearse(args.database, json.loads(Path(args.plan).read_text(encoding='utf-8'))), indent=2))


if __name__ == '__main__':
    main()

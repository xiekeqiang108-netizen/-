"""Offline SQLite backup verification and restore rehearsal; never activates a copy."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from .offline_source import inspect, isolated
from .db_migration import check, digest
from .runtime_lock import exclusive


def rehearse(source):
    with isolated(source) as (source,before), TemporaryDirectory(prefix='udf-restore19-') as tmp:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as src, closing(sqlite3.connect(Path(tmp)/'backup.db')) as backup, closing(sqlite3.connect(Path(tmp)/'restored.db')) as restored:
            check(src)
            expected = digest(src)
            src.backup(backup)
            check(backup)
            backup.backup(restored)
            check(restored)
            if digest(backup) != expected or digest(restored) != expected:
                raise ValueError('Logical restore mismatch')
            tables = src.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
    return {'status':'rehearsed','source_sha256':before,'logical_sha256':expected,'tables':tables,'restore_verified':True,'production_applied':False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('database'); p.add_argument('--confirm-offline',action='store_true')
    a = p.parse_args()
    if not a.confirm_offline: p.error('Stop UDF and all database writers first')
    with exclusive():
        print(json.dumps(rehearse(a.database), indent=2))

if __name__ == '__main__': main()

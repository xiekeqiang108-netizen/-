"""Offline paired Git/SQLite checkpoint and non-destructive recovery rehearsal."""
import argparse
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from .git_workspace import clean, git
from .db_migration import check
from .runtime_lock import exclusive


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def snapshot(source, target):
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        check(dst)


def create(root, database, destination):
    root, database, destination = map(lambda p: Path(p).absolute(), (root, database, destination))
    if root.is_symlink() or database.is_symlink() or not database.is_file():
        raise ValueError('Unsafe source')
    if destination.resolve().is_relative_to(root.resolve()):
        raise ValueError('Checkpoint must be outside repository')
    commit = clean(root)
    destination.mkdir(parents=True, exist_ok=False)
    git(root, 'bundle', 'create', str(destination/'code.bundle'), 'HEAD')
    snapshot(database, destination/'database.db')
    if clean(root) != commit:
        raise ValueError('Source changed during checkpoint')
    record = {'commit': commit, 'files': {n: sha(destination/n) for n in ('code.bundle','database.db')}}
    (destination/'checkpoint.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    return record


def rehearse(checkpoint, destination):
    checkpoint, destination = map(lambda p: Path(p).absolute(), (checkpoint, destination))
    record = json.loads((checkpoint/'checkpoint.json').read_text(encoding='utf-8'))
    if set(record['files']) != {'code.bundle','database.db'}:
        raise ValueError('Invalid checkpoint')
    for n, expected in record['files'].items():
        p = checkpoint/n
        if p.is_symlink() or sha(p) != expected:
            raise ValueError('Checkpoint fingerprint mismatch')
    destination.mkdir(parents=True, exist_ok=False)
    code = destination/'code'
    code.mkdir()
    git(code, 'init')
    git(code, 'fetch', '--no-tags', str(checkpoint/'code.bundle'), 'HEAD')
    git(code, 'checkout', '--detach', 'FETCH_HEAD')
    if clean(code) != record['commit']:
        raise ValueError('Commit mismatch')
    shutil.copyfile(checkpoint/'database.db', destination/'database.db')
    if sha(destination/'database.db') != record['files']['database.db']:
        raise ValueError('Database copy mismatch')
    with closing(sqlite3.connect((destination/'database.db').as_uri()+'?mode=ro', uri=True)) as db:
        check(db)
    return {'status':'rehearsed','commit':record['commit'],'production_modified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation', choices=['create','rehearse']); p.add_argument('source'); p.add_argument('destination'); p.add_argument('--database'); p.add_argument('--confirm-offline',action='store_true')
    a=p.parse_args()
    if not a.confirm_offline: p.error('Stop all project and database writers first')
    with exclusive():
        if a.operation=='create':
            if not a.database: p.error('--database required')
            result=create(a.source,a.database,a.destination)
        else: result=rehearse(a.source,a.destination)
        print(json.dumps(result,indent=2))

if __name__=='__main__': main()

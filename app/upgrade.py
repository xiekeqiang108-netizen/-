"""Offline side-by-side upgrade preparation; never activate or execute candidates."""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from .rollback import safe, fingerprint
from .deploy import prepare as deploy
from .runtime_lock import exclusive


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    if not root.is_dir():
        raise ValueError('Missing installed directory')
    result = {}
    for p in root.rglob('*'):
        safe(p)
        if p.is_file():
            result[p.relative_to(root).as_posix()] = sha(p)
        elif not p.is_dir():
            raise ValueError('Unsupported installed entry')
    return result


def plan(current, database, package, destination, entry):
    current, database, package, destination = map(safe, (current, database, package, destination))
    if destination.exists():
        raise ValueError('Destination already exists')
    for source in (current, database, package):
        if destination.is_relative_to(source) or source.is_relative_to(destination):
            raise ValueError('Overlapping destination')
    if not database.is_file() or not package.is_file() or database.is_relative_to(current):
        raise ValueError('Expected separate database and release package')
    if any(Path(str(database)+s).exists() for s in ('-wal','-shm','-journal')):
        raise ValueError('Database sidecars present; stop writers first')
    return dict(current=str(current), database=str(database), package=str(package), destination=str(destination), entry=entry,
                installed=inventory(current), database_sha256=sha(database), package_sha256=sha(package))


def prepare(current, database, package, destination, entry, approval):
    record = plan(current, database, package, destination, entry)
    if fingerprint(record) != approval:
        raise ValueError('Approval mismatch')
    dest = Path(record['destination'])
    dest.mkdir(exist_ok=False)
    result = dict(plan=record, approval=approval, active_modified=False, state='started')
    def save(state):
        result['state'] = state
        tmp = dest/'record.tmp'
        with tmp.open('w', encoding='utf-8') as f:
            json.dump(result, f, indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, dest/'record.json')
    save('started')
    try:
        # SQLite snapshot is independent; no migrations or application execution.
        with closing(sqlite3.connect(Path(record['database']).as_uri()+'?mode=ro', uri=True)) as src:
            if src.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise ValueError('Source database integrity failure')
            with closing(sqlite3.connect(dest/'database.db')) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)] or dst.execute('PRAGMA foreign_key_check').fetchone():
                    raise ValueError('Snapshot validation failed')
        deploy(record['package'], dest/'candidate', entry, record['package_sha256'])
        # Recheck sources without the destination existence constraint.
        if inventory(Path(record['current'])) != record['installed'] or sha(Path(record['database'])) != record['database_sha256'] or sha(Path(record['package'])) != record['package_sha256']:
            raise ValueError('Source changed during preparation')
        # Bind prepared outputs to the approved source plan. Later previews
        # must not bless a replaced snapshot or modified candidate.
        result['prepared_artifacts'] = {
            'candidate': inventory(dest/'candidate'),
            'database_sha256': sha(dest/'database.db'),
        }
        result['prepared_fingerprint'] = fingerprint({
            'approval': approval, 'artifacts': result['prepared_artifacts'],
        })
        save('candidate_ready')
    except Exception:
        save('failed'); raise
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('current','database','package','destination','entry'): p.add_argument(name)
    p.add_argument('--approve'); p.add_argument('--confirm-offline', action='store_true')
    a=p.parse_args()
    if not a.confirm_offline: p.error('Stop all writers before preparing upgrade')
    args=(a.current,a.database,a.package,a.destination,a.entry)
    with exclusive():
        if a.approve: result=prepare(*args,a.approve)
        else:
            record=plan(*args); result=dict(plan=record,approval=fingerprint(record))
        print(json.dumps(result,indent=2))

if __name__=='__main__': main()

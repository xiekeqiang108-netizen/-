"""Offline side-by-side rollback preparation; never overwrite the active project."""
import argparse
import json
import os
from pathlib import Path
from .version_checkpoint import create, rehearse, sha
from .path_guard import linked
from .runtime_lock import exclusive
from .delivery import clean


def safe(path):
    p = Path(path).absolute()
    if any(linked(x) for x in (p, *p.parents)):
        raise ValueError('Linked path denied')
    return p.resolve()


def plan(root, database, checkpoint):
    root, database, checkpoint = map(safe, (root, database, checkpoint))
    if not database.is_file() or database.is_relative_to(root):
        raise ValueError('Expected separate existing database')
    if any(Path(str(database)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('Database sidecars present; close writers and checkpoint first')
    for name in ('checkpoint.json', 'code.bundle', 'database.db'):
        if not safe(checkpoint/name).is_file():
            raise ValueError('Missing checkpoint file')
    return {'root': str(root), 'database': str(database), 'checkpoint': str(checkpoint),
            'current_commit': clean(root), 'current_database': sha(database),
            'target': {n: sha(checkpoint/n) for n in ('checkpoint.json','code.bundle','database.db')}}


def fingerprint(record):
    import hashlib
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def prepare(root, database, checkpoint, destination, approval):
    record = plan(root, database, checkpoint)
    if fingerprint(record) != approval:
        raise ValueError('Approval fingerprint mismatch')
    destination = safe(destination)
    for source in map(Path, (record['root'], record['checkpoint'], record['database'])):
        if destination.is_relative_to(source) or source.is_relative_to(destination):
            raise ValueError('Overlapping destination')
    destination.mkdir(parents=True, exist_ok=False)
    journal = dict(record, approval=approval, state='started', production_modified=False)
    def save(state):
        journal['state'] = state
        tmp = destination/'record.tmp'
        with tmp.open('w', encoding='utf-8') as f:
            json.dump(journal, f, indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, destination/'record.json')
    save('started')
    try:
        create(root, database, destination/'safety_checkpoint')
        save('safety_saved')
        rehearse(checkpoint, destination/'candidate')
        if plan(root, database, checkpoint) != record:
            raise ValueError('Source changed during preparation')
        save('candidate_ready')
    except Exception:
        save('failed'); raise
    return journal


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('root','database','checkpoint','destination'): p.add_argument(name)
    p.add_argument('--approve'); p.add_argument('--confirm-offline', action='store_true')
    a = p.parse_args()
    if not a.confirm_offline: p.error('Stop all writers first')
    with exclusive():
        if a.approve:
            result = prepare(a.root,a.database,a.checkpoint,a.destination,a.approve)
        else:
            result = plan(a.root,a.database,a.checkpoint)
            result = {'plan':result,'approval':fingerprint(result)}
        print(json.dumps(result,indent=2))

if __name__ == '__main__': main()

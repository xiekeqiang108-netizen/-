"""Offline reconciliation for creation of NEW UDF project directories only."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from .path_guard import directory_id, project_path, read_single_file
from .runtime_lock import exclusive
from .startup_preflight import runtime_root, safe_path

ACTIONS = ('project.created', 'project.cloned', 'project.template_imported')
CONFIG = b'{"schema_version":1,"environment":"development","features":{}}'


def files(name, description):
    return {'README.md': f'# {name}\n\n{description}\n'.encode(), 'project_config.json': CONFIG}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False).encode()


def sync(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def pending(root):
    parent = safe_path(root / '.udf-create' / 'pending')
    if not parent.exists():
        return []
    directory_id(parent)
    return sorted(p.name for p in parent.iterdir())


class PendingCreation(RuntimeError):
    pass


def guard(root):
    if pending(root):
        raise PendingCreation('Unresolved project creation. Run python -m app.project_recovery offline.')


def begin(root, project, audit, description):
    guard(root)
    folder = project_path(root, project.slug, fresh=True)
    payload = files(project.name, description)
    base = safe_path(root / '.udf-create')
    parent = safe_path(base / 'pending')
    parent.mkdir(parents=True, exist_ok=True)
    folder.parent.mkdir(exist_ok=True)
    sync(root)
    sync(base)
    ident = uuid4().hex
    record = dict(id=ident, slug=project.slug, project=project.id, audit=audit.id,
                  action=audit.action, root=list(directory_id(root)),
                  clone=description if audit.action == ACTIONS[1] else '',
                  hashes={k: digest(v) for k, v in payload.items()})
    tmp = base / (ident + '.tmp')
    write(tmp, encode(record))
    marker = parent / ident
    tmp.rename(marker)
    sync(parent)
    sync(base)
    folder.mkdir()
    sync(folder.parent)
    write(base / (ident + '.owner'), encode(list(directory_id(folder))))
    sync(base)
    for name, data in payload.items():
        write(folder / name, data)
    sync(folder)
    if inventory(folder) != record['hashes']:
        raise ValueError('Project file verification failed')
    return marker


def inventory(folder):
    directory_id(folder)
    result = {}
    for path in folder.iterdir():
        if path.name not in ('README.md', 'project_config.json'):
            raise ValueError('Unexpected project file')
        result[path.name] = digest(read_single_file(path))
    return result


def finish(marker):
    marker.unlink()
    sync(marker.parent)
    owner = marker.parent.parent / (marker.name + '.owner')
    owner.unlink(missing_ok=True)
    sync(owner.parent)


def inspect(root, ident):
    if not re.fullmatch('[a-f0-9]{32}', ident):
        raise ValueError('Invalid operation identifier')
    marker = safe_path(root / '.udf-create' / 'pending' / ident)
    raw = read_single_file(marker, 8193)
    r = json.loads(raw)
    if (len(raw) > 8192 or encode(r) != raw or r['id'] != ident or r['action'] not in ACTIONS
            or r['root'] != list(directory_id(root)) or type(r['project']) is not int
            or type(r['audit']) is not int or set(r['hashes']) != set(files('', ''))):
        raise ValueError('Invalid recovery record')
    folder = project_path(root, r['slug'])
    dbpath = safe_path(root / 'data' / 'udf.db')
    if not dbpath.is_file() or dbpath.stat().st_nlink != 1:
        raise ValueError('Invalid database')
    for suffix in ('-journal', '-wal', '-shm'):
        side = safe_path(Path(str(dbpath) + suffix))
        if side.exists() and (not side.is_file() or side.stat().st_nlink != 1):
            raise ValueError('Unsafe SQLite sidecar')
    with closing(sqlite3.connect(dbpath.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Database integrity failure')
        rows = db.execute('SELECT id,slug,name,description FROM projects WHERE slug=? OR id=?',
                          (r['slug'], r['project'])).fetchall()
        audit = db.execute('SELECT action,target,detail FROM audit_logs WHERE id=?', (r['audit'],)).fetchone()
    expected = (r['action'], r['slug'], f"project={r['project']}")
    payload = {}
    if rows or audit:
        if len(rows) != 1 or rows[0][:2] != (r['project'], r['slug']) or audit != expected:
            raise ValueError('Database identity conflict')
        desc = {ACTIONS[0]: rows[0][3], ACTIONS[1]: r['clone'],
                ACTIONS[2]: 'Imported from a UDF template.'}[r['action']]
        payload = files(rows[0][2], desc)
        if {k: digest(v) for k, v in payload.items()} != r['hashes']:
            raise ValueError('Database content changed')
    owner = marker.parent.parent / (ident + '.owner')
    quarantine = safe_path(marker.parent.parent / (ident + '.saved'))
    if quarantine.exists() and (folder.exists() or rows):
        raise ValueError('Conflicting copies')
    if rows and not folder.exists():
        raise ValueError('Committed project directory missing')
    actual = folder if folder.exists() else quarantine
    observed = {}
    if actual.exists():
        if read_single_file(owner, 256) != encode(list(directory_id(actual))):
            raise ValueError('Directory identity changed')
        observed = inventory(actual)
        if any(r['hashes'][k] != v for k, v in observed.items()):
            raise ValueError('User changes detected')
    missing = sorted(set(payload) - set(observed))
    action = 'restore_missing' if missing else 'verify_committed' if rows else 'quarantine' if folder.exists() else 'verify_absent'
    plan = dict(id=ident, slug=r['slug'], action=action, missing=missing,
                marker_sha256=digest(raw), observed=observed, saved=quarantine.exists())
    return plan, payload, marker, folder, quarantine


def preview(root, ident):
    plan = inspect(root, ident)[0]
    return dict(plan, approval=digest(encode(plan)))


def recover(root, ident, approval):
    plan, payload, marker, folder, quarantine = inspect(root, ident)
    if approval != digest(encode(plan)):
        raise ValueError('Stale or incorrect approval')
    if plan['action'] == 'quarantine':
        folder.rename(quarantine)
        sync(folder.parent)
        sync(quarantine.parent)
    elif plan['missing']:
        for name in plan['missing']:
            write(folder / name, payload[name])
        sync(folder)
    after = inspect(root, ident)[0]
    expected = 'verify_committed' if payload else 'verify_absent'
    if after['action'] != expected or after['marker_sha256'] != plan['marker_sha256']:
        raise ValueError('Post-recovery verification failed')
    receipt = marker.parent.parent / (ident + '.' + uuid4().hex + '.json')
    write(receipt, encode(dict(before=plan, approval=approval, after=after)))
    sync(receipt.parent)
    finish(marker)
    return after


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', nargs=2, metavar=('ID', 'APPROVAL'))
    args = parser.parse_args()
    try:
        root = safe_path(runtime_root())
        with exclusive(root):
            if args.apply:
                print(json.dumps(recover(root, *args.apply)))
            else:
                print(json.dumps([preview(root, i) for i in pending(root)], indent=2))
    except (OSError, ValueError, TypeError, RuntimeError, KeyError, sqlite3.Error) as exc:
        print('Recovery stopped:', type(exc).__name__, 'Preserve the runtime directory for manual review.')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

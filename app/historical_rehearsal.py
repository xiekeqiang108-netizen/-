"""D01 offline UDF SQLite rehearsal. Only trusted, stopped historical UDF copies.
Never starts the server or applies migration to the source database.
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from .startup_preflight import safe_path, SOURCE


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

MAX_BYTES = 128 * 1024**2
MAX_ROWS = 1_000_000


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def readonly(path):
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=3)
    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA trusted_schema=OFF')
    return closing(db)


def source_hash(path):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError('Expected nonempty SQLite database <=128 MiB')
    if any(safe_path(Path(str(path)+suffix)).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('Database sidecars present; stop writers and review offline')
    return sha(path)


def check(db):
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise ValueError('Integrity check failed')
    if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
        raise ValueError('Foreign key check failed')


def snapshot(source, target):
    if target.exists():
        raise FileExistsError('Snapshot target exists')
    deadline = time.monotonic()+60
    def progress(*_):
        if time.monotonic() > deadline:
            raise TimeoutError('Snapshot timeout')
    with readonly(source) as src, closing(sqlite3.connect(target, timeout=3)) as dst:
        check(src)
        src.backup(dst, pages=128, progress=progress, sleep=.05)
        check(dst)


def columns(db, name):
    rows = db.execute(f'PRAGMA table_xinfo({quote(name)})').fetchall()
    if any(r[6] for r in rows):
        raise ValueError('Hidden or generated columns require manual review')
    return [r[1] for r in rows]


def catalog(db):
    rows = db.execute('PRAGMA table_list').fetchall()
    if any(r[2] in ('virtual','shadow') for r in rows):
        raise ValueError('Virtual tables require manual review')
    return {r[1]: columns(db,r[1]) for r in rows if r[0]=='main' and r[2]=='table' and not r[1].startswith('sqlite_')}


def row_digest(db, table, cols):
    hashes = []
    for row in db.execute('SELECT '+','.join(map(quote,cols))+' FROM '+quote(table)):
        if len(hashes) >= MAX_ROWS:
            raise ValueError('Row limit exceeded; manual review required')
        h = hashlib.sha256()
        for v in row:
            if isinstance(v, bytes): tag, raw = b'b', v
            elif isinstance(v, str): tag, raw = b's', v.encode('utf-8')
            elif v is None: tag, raw = b'n', b''
            elif isinstance(v, int): tag, raw = b'i', str(v).encode()
            else: tag, raw = b'f', v.hex().encode()
            h.update(tag + len(raw).to_bytes(8,'big') + raw)
        hashes.append(h.digest())
    h = hashlib.sha256()
    for value in sorted(hashes): h.update(value)
    return {'rows': len(hashes), 'sha256': h.hexdigest()}


def inventory(path, projection=None):
    with readonly(path) as db:
        check(db)
        actual = catalog(db)
        selected = actual if projection is None else projection
        for name, cols in selected.items():
            if name not in actual or not set(cols)<=set(actual[name]):
                raise ValueError('Original table or column missing')
        data = {name: row_digest(db,name,cols) for name,cols in sorted(selected.items())}
        objects = {(r[0],r[1]): r[2] for r in db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
        return actual,data,objects


def constraints(db, name):
    # Compare FK groups without depending on SQLite's constraint identifiers.
    fk = {}
    for r in db.execute(f'PRAGMA foreign_key_list({quote(name)})'):
        fk.setdefault(r[0],[]).append(tuple(r[1:]))
    indexes = []
    for r in db.execute(f'PRAGMA index_list({quote(name)})'):
        # Index names can differ across historical builds; compare semantics.
        keys = tuple(tuple(x[2:5]) for x in db.execute(f'PRAGMA index_xinfo({quote(r[1])})') if x[5])
        indexes.append((r[2],r[4],keys))
    return Counter(tuple(sorted(v)) for v in fk.values()), Counter(indexes)


def constraint_gaps(trial, reference):
    gaps = []
    with readonly(trial) as a, readonly(reference) as b:
        actual=catalog(a)
        for name in sorted(catalog(b)):
            if name not in actual:
                gaps.append({'table':name,'missing_table':True}); continue
            af,ai=constraints(a,name); bf,bi=constraints(b,name)
            if bf-af or bi-ai:
                gaps.append({'table':name,'missing_foreign_keys':sum((bf-af).values()),'missing_indexes':sum((bi-ai).values())})
    return gaps


def migrate_copy(root):
    # Only the new runtime root is supplied to the actual startup schema path.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('UDF_','OPENAI_','PYTHON'))}
    env.update(UDF_RUNTIME_ROOT=str(root),UDF_ENABLE_SCHEDULER='0',UDF_OWNER_TOKEN='offline-rehearsal-only-not-a-real-token')
    result = subprocess.run([sys.executable,'-c','import app.main'], cwd=SOURCE, env=env,
                            capture_output=True, timeout=90)
    if result.returncode:
        # Do not echo SQL statements or application data to the report.
        raise RuntimeError('Schema initialization subprocess failed')


def rehearse(source, destination):
    source,destination=(safe_path(safe_path(p).resolve()) for p in (source,destination))
    fingerprint=source_hash(source)
    if destination.exists() or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError('Destination must be new and separate')
    if shutil.disk_usage(destination.parent).free < 5*source.stat().st_size + 128*1024**2:
        raise ValueError('Insufficient rehearsal disk space')
    destination.mkdir(mode=0o700)
    result={'state':'started','source_sha256':fingerprint,'production_applied':False,'production_ready':False,
            'started_utc':datetime.now(timezone.utc).isoformat(),'build_info_sha256':sha(SOURCE/'BUILD_INFO.json')}
    def save():
        tmp=destination/'report.tmp'
        with tmp.open('w',encoding='utf-8') as f:
            json.dump(result,f,indent=2,ensure_ascii=True); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,destination/'report.json')
    save()
    try:
        backup=destination/'before.db'; restore=destination/'restored.db'
        runtime=destination/'trial'; trial=runtime/'data'/'udf.db'
        trial.parent.mkdir(parents=True)
        snapshot(source,backup)
        result['backup_sha256']=sha(backup)
        old, before, objects=inventory(backup)
        result['before']=before
        snapshot(backup,trial)
        migrate_copy(runtime)
        _,after,after_objects=inventory(trial,old)
        result['original_data_preserved']=after==before
        result['original_objects_preserved']=all(after_objects.get(k)==v for k,v in objects.items() if k!=('table','tasks'))
        if not result['original_data_preserved'] or not result['original_objects_preserved']:
            raise ValueError('Original data or schema objects changed')
        first=inventory(trial)
        migrate_copy(runtime)
        result['repeat_unchanged']=inventory(trial)==first
        if not result['repeat_unchanged']:
            raise ValueError('Repeat migration changed data or schema')
        ref=destination/'reference'; ref.mkdir()
        migrate_copy(ref)
        result['constraint_gaps']=constraint_gaps(trial,ref/'data'/'udf.db')
        snapshot(backup,restore)
        result['restore_verified']=inventory(restore)==(old,before,objects)
        if not result['restore_verified'] or sha(backup)!=result['backup_sha256']:
            raise ValueError('Backup restore verification failed')
        result['trial_sha256']=sha(trial); result['restored_sha256']=sha(restore)
        result['state']='manual_review_required' if result['constraint_gaps'] else 'rehearsed'
    except Exception as exc:
        result.update(state='failed',error_type=type(exc).__name__)
        raise
    finally:
        try: result['source_unchanged']=source_hash(source)==fingerprint
        except (OSError,ValueError): result['source_unchanged']=False
        if not result['source_unchanged']: result['state']='failed_source_changed'
        result['finished_utc']=datetime.now(timezone.utc).isoformat()
        save()
    if not result['source_unchanged']:
        raise RuntimeError('Source changed during rehearsal')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path); p.add_argument('destination',type=Path)
    p.add_argument('--confirm-offline',action='store_true')
    a=p.parse_args()
    if not a.confirm_offline: p.error('Stop all writers and confirm offline')
    try: result=rehearse(a.database,a.destination)
    except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as exc:
        print('Rehearsal blocked: '+type(exc).__name__,file=sys.stderr); return 2
    print('Rehearsal: '+result['state'])
    return 0 if result['state']=='rehearsed' else 2


if __name__=='__main__': sys.exit(main())

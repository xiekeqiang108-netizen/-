"""Offline, review-only R01 workspace migration. Never executes ZIP content.
Run only with all UDF services stopped and original files backed up.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from sqlalchemy import text
from ..db import DB_PATH, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources, list_tasks_in_session
from .snapshot_records import BoundReview, PrimarySnapshot, validate
from .workspace import HEX, MAX_BYTES, sha, inventory

MAX_DB = 128 * 1024 * 1024
MAX_ROWS = 256
MAX_TOTAL = 64 * 1024 * 1024


def file_digest(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_DB:
        raise ValueError('invalid or oversized legacy database')
    if any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('legacy SQLite sidecars exist; stop old service and checkpoint safely first')
    return _digest(path)


def _digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def read_legacy(path):
    path = Path(path).absolute()
    if path.resolve() == DB_PATH.resolve() or (path.exists() and DB_PATH.exists() and path.samefile(DB_PATH)):
        raise ValueError('legacy and primary database must be different')
    fingerprint = file_digest(path)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.execute('BEGIN')
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('legacy database integrity check failed')
        schema = conn.execute("SELECT type FROM sqlite_master WHERE name='candidate_workspace'").fetchall()
        if schema != [('table',)]:
            raise ValueError('missing legacy workspace table')
        cols = [r[1] for r in conn.execute('PRAGMA table_info(candidate_workspace)')]
        if cols != ['project','task','binding','baseline','revision','snapshot','actor']:
            raise ValueError('unexpected legacy table schema')
        count,total,largest = conn.execute('SELECT count(*),coalesce(sum(length(snapshot)),0),coalesce(max(length(snapshot)),0) FROM candidate_workspace').fetchone()
        if count>MAX_ROWS or total>MAX_TOTAL or largest>MAX_BYTES:
            raise ValueError('legacy workspace exceeds migration bounds')
        rows = conn.execute('SELECT project,task,binding,baseline,revision,snapshot,actor FROM candidate_workspace ORDER BY project,task,binding,revision').fetchall()
        if file_digest(path)!=fingerprint:
            raise ValueError('legacy database changed during inspection')
    keys=set()
    for project,task,binding,baseline,revision,blob,actor in rows:
        if not isinstance(project,str) or not project.isascii() or not project.isdecimal() or len(project)>18 or int(project)<=0 or str(int(project))!=project:
            raise ValueError('invalid project identity')
        if actor!='owner' or any(not isinstance(x,str) or not HEX.fullmatch(x) for x in (task,binding,baseline,revision)) or not isinstance(blob,bytes) or sha(blob)!=revision:
            raise ValueError('invalid legacy snapshot metadata')
        inventory(blob)
        key=(project,task,binding,revision)
        if key in keys: raise ValueError('duplicate legacy snapshot')
        keys.add(key)
    return path,fingerprint,rows


def backup_primary(destination):
    path=Path(destination).absolute()
    # Exclusive creation: never overwrite a prior backup or the original.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.close(fd)
    with closing(sqlite3.connect(DB_PATH.as_uri()+'?mode=ro',uri=True,timeout=3)) as src, closing(sqlite3.connect(path,timeout=3)) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
            raise ValueError('primary backup integrity failed')
    return str(path)


def migrate(path, approval=None, backup=None):
    path,digest,rows=read_legacy(path)
    srcs={int(r[0]):sources(int(r[0])) for r in rows}
    manifest=[]; pending=[]
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        tasks={pid:list_tasks_in_session(db,pid,src)['tasks'] for pid,src in srcs.items()}
        for project,task,binding,baseline,revision,blob,actor in rows:
            pid=int(project); src=srcs[pid]; match=[]
            for row in tasks[pid]:
                if row['plan']['issue']['issue_id']!=task: continue
                # Recompute historical binding solely for preservation, never for execution.
                review=BoundReview(pid,[dict(row,current=True)],src[1])
                expected=review.preview(project,task,actor,src[1],blob)
                if (expected['binding'],expected['baseline'],expected['revision'])==(binding,baseline,revision): match.append(row)
            if len(match)!=1: raise ValueError('legacy snapshot has no unique validated task binding')
            key=(pid,task,binding,revision)
            existing=db.get(PrimarySnapshot,key)
            if existing is not None:
                validate(existing,baseline)
                if existing.snapshot!=blob: raise ValueError('conflicting primary snapshot')
            else:
                pending.append(PrimarySnapshot(project_id=pid,task=task,binding=binding,baseline=baseline,revision=revision,snapshot=blob,actor=actor))
            manifest.append(dict(project_id=pid,task=task,binding=binding,baseline=baseline,revision=revision,size_bytes=len(blob),current=match[0]['current'],already_present=existing is not None))
        plan=dict(source_sha256=digest,source_path=str(path),rows=manifest,insert_count=len(pending),execution_allowed=False)
        fingerprint=sha(json.dumps(plan,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
        if approval is None: return dict(plan=plan,approval=fingerprint,applied=False)
        if approval!=fingerprint: raise ValueError('migration approval stale; preview again')
        if not backup: raise ValueError('explicit new primary backup path required')
        saved_backup=backup_primary(backup)
        if file_digest(path)!=digest: raise ValueError('legacy database changed; no migration committed')
        db.add_all(pending)
        db.add(AuditLog(action='import.workspace_legacy_migrated_r03',target='workspace',detail=fingerprint))
        db.commit()
        return dict(plan=plan,approval=fingerprint,applied=True,backup=saved_backup,source_retained=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('legacy',type=Path); p.add_argument('--apply',metavar='APPROVAL'); p.add_argument('--backup',type=Path)
    a=p.parse_args()
    try:
        print(json.dumps(migrate(a.legacy,a.apply,a.backup),ensure_ascii=False,indent=2))
    except Exception as exc:
        p.exit(1,f'Migration refused: {exc}\n')

if __name__=='__main__': main()

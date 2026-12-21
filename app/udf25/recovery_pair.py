"""Offline review-only backup/restore of one candidate ZIP and the main database.
Stop all writers before use. Copies contain confidential data. Never activate restored DB.
"""
import argparse
import json
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from sqlalchemy import text
from ..db import DB_PATH, SessionLocal
from ..import_tasks import sources
from ..path_guard import linked
from ..project_import import canonical
from .authorization import current
from .snapshot_records import PrimarySnapshot, validate
from .workspace import HEX, MAX_BYTES, sha, inventory
from .legacy_migration import MAX_DB, backup_primary
from .route_guards import _legacy_guard

FILES={'review-copy.sqlite','candidate.zip','manifest.json'}

def checked(path):
    p=Path(os.path.abspath(path))
    if any(linked(x) for x in (p,*p.parents)): raise ValueError('linked path denied')
    return p

def read_file(path,limit):
    path=checked(path); info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit: raise ValueError('unsafe file')
    with path.open('rb') as f: data=f.read(limit+1)
    if len(data)>limit: raise ValueError('file size limit')
    return data

def write_new(path,data):
    with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:
        f.write(data); f.flush(); os.fsync(f.fileno())

def db_candidate(path,plan,raw):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as c:
        c.execute('PRAGMA query_only=ON'); c.execute('PRAGMA trusted_schema=OFF')
        if c.execute('PRAGMA quick_check').fetchall()!=[('ok',)]: raise ValueError('database integrity mismatch')
        if c.execute("SELECT type FROM sqlite_master WHERE name='candidate_workspace_r25'").fetchall()!=[('table',)]: raise ValueError('missing workspace table')
        rows=c.execute('SELECT baseline,snapshot,actor FROM candidate_workspace_r25 WHERE project_id=? AND task=? AND binding=? AND revision=?',
                       (plan['project_id'],plan['issue_id'],plan['binding'],plan['revision'])).fetchall()
        if rows!=[(plan['baseline'],raw,'owner')]: raise ValueError('database/candidate mismatch')

def plan_for(db,pid,issue,revision,src):
    if not all(isinstance(x,str) and HEX.fullmatch(x) for x in (issue,revision)): raise ValueError('invalid identity')
    binding,baseline=current(db,pid,issue,src,revision)
    row=db.get(PrimarySnapshot,(pid,issue,binding,revision)); validate(row,baseline)
    return dict(protocol='r05-offline-review-pair-v1',project_id=pid,issue_id=issue,binding=binding,baseline=baseline,
                revision=revision,execution_allowed=False,activation_allowed=False),row.snapshot

def preview(pid,issue,revision):
    _legacy_guard(); src=sources(pid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE')); plan,_=plan_for(db,pid,issue,revision,src)
        return dict(plan=plan,fingerprint=sha(canonical(plan).encode()))

def create(pid,issue,revision,destination,approval):
    _legacy_guard(); src=sources(pid); destination=checked(destination)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE')); plan,raw=plan_for(db,pid,issue,revision,src)
        if sha(canonical(plan).encode())!=approval: raise ValueError('stale approval')
        # Main-db lock excludes writers. Backup reads committed state via a separate connection.
        if not DB_PATH.is_file() or DB_PATH.stat().st_size>MAX_DB: raise ValueError('database size limit')
        destination.mkdir(mode=0o700,exist_ok=False)
        dbpath=destination/'review-copy.sqlite'; backup_primary(dbpath)
        database=read_file(dbpath,MAX_DB); db_candidate(dbpath,plan,raw)
        write_new(destination/'candidate.zip',raw)
        manifest=dict(plan=plan,files={'review-copy.sqlite':sha(database),'candidate.zip':sha(raw)})
        payload=canonical(manifest).encode(); write_new(destination/'manifest.json',payload)
        return dict(manifest=manifest,fingerprint=sha(payload),status='review_pair_created_not_activated')

def verify(directory,fingerprint):
    directory=checked(directory)
    if set(p.name for p in directory.iterdir())!=FILES: raise ValueError('incomplete or unexpected pair')
    payload=read_file(directory/'manifest.json',8192)
    if sha(payload)!=fingerprint: raise ValueError('manifest fingerprint mismatch')
    manifest=json.loads(payload); plan=manifest['plan']
    if (canonical(manifest).encode()!=payload or set(manifest)!= {'plan','files'} or
        plan['protocol']!='r05-offline-review-pair-v1' or plan['activation_allowed'] is not False or plan['execution_allowed'] is not False or
        type(plan['project_id']) is not int or plan['project_id']<=0 or
        any(not isinstance(plan[k],str) or not HEX.fullmatch(plan[k]) for k in ('issue_id','binding','baseline','revision'))):
        raise ValueError('invalid manifest')
    database=read_file(directory/'review-copy.sqlite',MAX_DB); raw=read_file(directory/'candidate.zip',MAX_BYTES)
    if manifest['files']!={'review-copy.sqlite':sha(database),'candidate.zip':sha(raw)} or sha(raw)!=plan['revision']:
        raise ValueError('pair content mismatch')
    inventory(raw); db_candidate(directory/'review-copy.sqlite',plan,raw)
    return manifest, {'review-copy.sqlite':database,'candidate.zip':raw,'manifest.json':payload}

def restore(directory,fingerprint,destination):
    _,files=verify(directory,fingerprint); destination=checked(destination)
    destination.mkdir(mode=0o700,exist_ok=False)
    for name in ('review-copy.sqlite','candidate.zip','manifest.json'): write_new(destination/name,files[name])
    verify(destination,fingerprint)
    return dict(fingerprint=fingerprint,status='restored_review_copy_not_activated',execution_allowed=False,activation_allowed=False)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['preview','create','verify','restore']); p.add_argument('--project',type=int); p.add_argument('--issue'); p.add_argument('--revision'); p.add_argument('--source'); p.add_argument('--destination'); p.add_argument('--fingerprint'); p.add_argument('--confirm-offline',action='store_true'); a=p.parse_args()
    if not a.confirm_offline: p.error('Stop all UDF services and writers, confirm offline')
    from .. import models, import_tasks, import_issue_review, import_architecture_issues, import_issues, project_import
    if a.action in ('preview','create'):
        if not a.project or not a.issue or not a.revision: p.error('project, issue, revision required')
        if a.action=='preview': result=preview(a.project,a.issue,a.revision)
        else:
            if not a.destination or not a.fingerprint: p.error('destination and reviewed fingerprint required')
            result=create(a.project,a.issue,a.revision,a.destination,a.fingerprint)
    else:
        if not a.source or not a.fingerprint: p.error('source and fingerprint required')
        if a.action=='verify': result=dict(manifest=verify(a.source,a.fingerprint)[0],status='verified_not_activated')
        else:
            if not a.destination: p.error('destination required')
            result=restore(a.source,a.fingerprint,a.destination)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__': main()

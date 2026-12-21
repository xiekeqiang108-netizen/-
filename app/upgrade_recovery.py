"""Offline recovery copy for a prepared upgrade; never activate either version."""
import argparse
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from .upgrade import inventory, sha
from .rollback import safe, fingerprint
from .runtime_lock import exclusive


def check_db(path):
    path = safe(path)
    if not path.is_file() or path.stat().st_nlink != 1 or any(Path(str(path)+s).exists() for s in ('-wal','-shm','-journal')):
        raise ValueError('Missing database or active sidecars')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Database validation failed')


def plan(upgrade, destination):
    upgrade, destination = map(safe, (upgrade, destination))
    record=json.loads(safe(upgrade/'record.json').read_text(encoding='utf-8'))
    old=record['plan']
    if record['state']!='candidate_ready' or record['active_modified'] is not False or fingerprint(old)!=record['approval'] or Path(old['destination'])!=upgrade:
        raise ValueError('Invalid upgrade record')
    current, database, package=map(safe,(old['current'],old['database'],old['package']))
    if destination.exists() or any(destination.is_relative_to(p) or p.is_relative_to(destination) for p in (upgrade,current,database,package)):
        raise ValueError('Unsafe recovery destination')
    check_db(database); check_db(upgrade/'database.db')
    if inventory(current)!=old['installed'] or sha(database)!=old['database_sha256'] or sha(package)!=old['package_sha256']:
        raise ValueError('Original sources changed')
    candidate=inventory(upgrade/'candidate')
    artifacts={'candidate':candidate,'database_sha256':sha(upgrade/'database.db')}
    if (record.get('prepared_artifacts') != artifacts or
            record.get('prepared_fingerprint') != fingerprint({'approval':record['approval'],'artifacts':artifacts})):
        raise ValueError('Prepared artifacts mismatch or legacy unsealed upgrade; prepare again')
    return dict(upgrade=str(upgrade),destination=str(destination),record_sha256=sha(upgrade/'record.json'),old=old,candidate=candidate,snapshot_sha256=sha(upgrade/'database.db'))


def prepare(upgrade, destination, approval):
    record=plan(upgrade,destination)
    if fingerprint(record)!=approval: raise ValueError('Approval mismatch')
    dest=Path(record['destination']); dest.mkdir(exist_ok=False)
    state=dict(plan=record,approval=approval,state='started',active_modified=False)
    def save(status):
        state['state']=status
        temp=dest/'recovery.tmp'
        with temp.open('x',encoding='utf-8') as f:
            json.dump(state,f,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(temp,dest/'recovery.json')
    save('started')
    try:
        old=record['old']; code=dest/'code'; code.mkdir()
        for name in old['installed']:
            source=safe(Path(old['current'])/name); target=code/name
            target.parent.mkdir(parents=True,exist_ok=True)
            with source.open('rb') as src, target.open('xb') as out: shutil.copyfileobj(src,out)
        shutil.copyfile(safe(old['database']),dest/'database.db')
        check_db(dest/'database.db')
        if inventory(code)!=old['installed'] or sha(dest/'database.db')!=old['database_sha256']:
            raise ValueError('Recovery copy mismatch')
        # Recheck the source plan before recording completion; destination is now present.
        if inventory(Path(old['current']))!=old['installed'] or sha(Path(old['database']))!=old['database_sha256'] or sha(Path(old['package']))!=old['package_sha256'] or inventory(Path(record['upgrade'])/'candidate')!=record['candidate'] or sha(Path(record['upgrade'])/'database.db')!=record['snapshot_sha256'] or sha(Path(record['upgrade'])/'record.json')!=record['record_sha256']:
            raise ValueError('Source changed during recovery preparation')
        save('recovery_ready')
    except Exception:
        save('failed'); raise
    return state


def verify(directory, approval):
    directory=safe(directory)
    record=json.loads(safe(directory/'recovery.json').read_text(encoding='utf-8'))
    p=record['plan']
    if record['state']!='recovery_ready' or record['approval']!=approval or fingerprint(p)!=approval or record['active_modified'] is not False or Path(p['destination'])!=directory:
        raise ValueError('Recovery record mismatch')
    check_db(directory/'database.db')
    if inventory(directory/'code')!=p['old']['installed'] or sha(directory/'database.db')!=p['old']['database_sha256']:
        raise ValueError('Recovery copy mismatch')
    return {'verified':True,'active_modified':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('upgrade'); parser.add_argument('destination'); parser.add_argument('--approve'); parser.add_argument('--confirm-offline',action='store_true')
    a=parser.parse_args()
    if not a.confirm_offline: parser.error('Stop all writers first')
    with exclusive():
        if a.approve: result=prepare(a.upgrade,a.destination,a.approve)
        else:
            p=plan(a.upgrade,a.destination); result=dict(plan=p,approval=fingerprint(p))
        print(json.dumps(result,indent=2))

if __name__=='__main__': main()

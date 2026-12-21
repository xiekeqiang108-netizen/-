"""R07B local operator observation only, not an unlock or cleanup command.
A missing container is not proof a delayed create cannot complete.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from fastapi import HTTPException
from sqlalchemy import text
from ..db import DB_PATH, SessionLocal
from . import authorization as auth
from .isolated_runner import LocalDocker, BLOCKED
from .run_diagnostics import bound_record
from .workspace import HEX


def record_for(pid,issue,grant):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        record,_,_=bound_record(db,pid,issue,grant)
        if record['state'] not in BLOCKED:
            raise HTTPException(409,'仅未确认执行允许此排查入口')
        return record


def observe(pid,issue,grant):
    if os.getenv('UDF_ENABLE_R07B_RECOVERY_CHECK')!='1':
        raise ValueError('R07B local recovery observation disabled')
    if type(pid) is not int or pid<1 or not all(isinstance(v,str) and HEX.fullmatch(v) for v in (issue,grant)):
        raise ValueError('invalid identity')
    record=record_for(pid,issue,grant)
    token=record['start']['run_token']
    state='observation_unknown'; container_id=None
    with tempfile.TemporaryDirectory(prefix='udf-r07b-observe-') as directory:
        try:
            docker=LocalDocker(Path(directory))
            if docker.checked(['info','--format','{{.OSType}}'])!='linux': raise ValueError('invalid engine')
            args=['container','ls','--all','--no-trunc','--filter','label=udf.r07.run='+token,'--format','{{.ID}}']
            found=docker.checked(args).splitlines()
            if not found:
                state='not_observed_on_this_daemon'
            elif len(found)==1 and HEX.fullmatch(found[0]):
                d=json.loads(docker.checked(['container','inspect','--format','{{json .}}',found[0]]))
                allowed={'created','running','paused','restarting','removing','exited','dead'}
                if (d['Id']!=found[0] or d['Name']!='/udf-r07-'+token or d['Config']['Labels'].get('udf.r07.run')!=token
                        or d['Image']!=record['start']['policy']['image_id'] or d['State']['Status'] not in allowed):
                    raise ValueError('container identity mismatch')
                if docker.checked(args).splitlines()!=found: raise ValueError('container listing changed')
                state='observed_'+d['State']['Status'];container_id=found[0]
        except Exception:
            state='observation_unknown';container_id=None
    # No persisted observation, no approval reuse, and no global lock release.
    if record_for(pid,issue,grant)!=record:
        raise HTTPException(409,'排查期间执行记录变化')
    data=dict(protocol='r07b-local-observation-v1', project_id=pid, issue_id=issue, intent_id=grant,
              start_fingerprint=record['start_fingerprint'], result_fingerprint=record['result_fingerprint'],
              state=state, container_id=container_id, observed_at=auth.now(),
              cleanup_proven=False, unlocked=False, retry_allowed=False, execution_allowed=False)
    return dict(data,fingerprint=auth.digest(data))


def main():
    p=argparse.ArgumentParser(description='Read-only local Docker observation; never unlocks R07 runs')
    p.add_argument('--project',type=int,required=True);p.add_argument('--issue',required=True);p.add_argument('--intent',required=True)
    p.add_argument('--confirm-local-offline',action='store_true',required=True)
    args=p.parse_args()
    if not DB_PATH.is_file(): p.error('Original database missing; do not use a recovery copy')
    try:
        print(json.dumps(observe(args.project,args.issue,args.intent),ensure_ascii=False,indent=2)); return 0
    except (HTTPException,ValueError) as exc:
        print(str(exc),file=sys.stderr);return 2
    except Exception:
        print('Observation failed; keep execution blocked',file=sys.stderr);return 3

if __name__=='__main__': sys.exit(main())

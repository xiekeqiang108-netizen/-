"""R10C local administrator stop request. No unlock or acceptance authority.
A durable marker invalidates a result even when the daemon stop races with start.
Only a uniquely identified running container can receive the fixed kill command.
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
from ..models import AuditLog
from ..project_import import canonical
from . import authorization as auth
from . import isolated_runner as runner
from .run_diagnostics import bound_record
from .workspace import HEX


def enabled(pid, issue, ident):
    if os.getenv('UDF_ENABLE_R10C_LOCAL_STOP') != '1':
        raise ValueError('R10C local stop disabled')
    if type(pid) is not int or pid < 1 or not all(isinstance(v,str) and HEX.fullmatch(v) for v in (issue,ident)):
        raise ValueError('invalid identity')


def plan_for(db, pid, issue, ident):
    record, _, _ = bound_record(db,pid,issue,ident)
    if record['state'] != 'started' or record['stop_request'] is not None:
        raise HTTPException(409,'仅未结束且未请求停止的执行允许此操作')
    data = dict(protocol='r10c-stop-preview-v1',project_id=pid,issue_id=issue,intent_id=ident,
                start_fingerprint=record['start_fingerprint'], state=record['state'])
    return record, dict(data,approval=auth.digest(data),execution_allowed=False,unlocked=False)


def preview(pid, issue, ident):
    enabled(pid,issue,ident)
    with SessionLocal() as db:
        return plan_for(db,pid,issue,ident)[1]


def reserve_stop(pid, issue, ident, approval):
    enabled(pid,issue,ident)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        record, plan = plan_for(db,pid,issue,ident)
        if approval != plan['approval'] or auth.now() < record['start']['started_at']:
            raise HTTPException(409,'停止审批失效')
        data = dict(protocol='r10c-stop-v1',intent_id=ident,project_id=pid,issue_id=issue,
                    start_fingerprint=record['start_fingerprint'],requested_at=auth.now())
        fp = auth.digest(data)
        db.add(runner.CandidateStop(intent_id=ident,payload=canonical(data),fingerprint=fp))
        db.add(AuditLog(action=runner.STOP_REQUEST,target=ident,detail=fp))
        db.commit()
        return record['start'], fp


def signal_container(docker, start):
    token = start['run_token']
    if docker.checked(['info','--format','{{.OSType}}']) != 'linux':
        return 'engine_unverified'
    args = ['container','ls','--all','--no-trunc','--filter','label=udf.r07.run='+token,'--format','{{.ID}}']
    found = docker.checked(args).splitlines()
    if not found: return 'not_observed'
    if len(found) != 1 or not HEX.fullmatch(found[0]): return 'identity_unverified'
    ident = found[0]
    def inspect():
        d = json.loads(docker.checked(['container','inspect','--format','{{json .}}',ident]))
        if (d['Id'] != ident or d['Name'] != '/udf-r07-'+token or d['Image'] != start['policy']['image_id']
                or d['Config']['Labels'].get('udf.r07.run') != token): raise ValueError('identity mismatch')
        return d['State']['Status']
    status = inspect()
    if status != 'running': return 'not_running_observed'
    if docker.checked(args).splitlines() != found or inspect() != 'running': return 'identity_unverified'
    docker.checked(['container','kill','--signal=KILL',ident])
    # An acknowledged signal is not proof of cleanup, daemon identity or terminal state.
    return 'kill_acknowledged'


def request(pid, issue, ident, approval):
    start, fp = reserve_stop(pid,issue,ident,approval)
    state = 'signal_unconfirmed'
    try:
        with tempfile.TemporaryDirectory(prefix='udf-r10c-stop-') as tmp:
            state = signal_container(runner.LocalDocker(Path(tmp)),start)
    except Exception:
        pass
    return dict(protocol='r10c-stop-result-v1',intent_id=ident,stop_request_fingerprint=fp,
                signal_status=state,cleanup_proven=False,unlocked=False,retry_allowed=False,acceptance_allowed=False)


def main():
    p=argparse.ArgumentParser(description='Local targeted cancellation; never unlocks execution')
    p.add_argument('--project',type=int,required=True);p.add_argument('--issue',required=True);p.add_argument('--intent',required=True)
    p.add_argument('--approval');p.add_argument('--confirm-local-admin',action='store_true',required=True)
    a=p.parse_args()
    if not DB_PATH.is_file(): p.error('Original database missing')
    try:
        result = preview(a.project,a.issue,a.intent) if a.approval is None else request(a.project,a.issue,a.intent,a.approval)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (HTTPException,ValueError) as exc:
        print(str(exc),file=sys.stderr);return 2
    except Exception:
        print('Stop status unknown; keep execution blocked and inspect locally',file=sys.stderr);return 3

if __name__=='__main__': sys.exit(main())

"""R07: explicit local CLI execution of a consumed R05 claim.
No HTTP execution endpoint. Never treats candidate-controlled output as acceptance.
The Docker daemon, CLI, local image and local administrator are trusted prerequisites.
"""
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from fastapi import APIRouter, HTTPException
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources
from ..project_import import canonical
from ..docker_runner import run_bounded, RunnerOutputLimit
from . import authorization as auth
from .iteration_history import history_for
from .snapshot_records import PrimarySnapshot, validate
from .route_guards import _legacy_guard, _map_error
from .workspace import HEX, inventory, sha

router = APIRouter(prefix='/api/project-inspection/projects')
START = 'import.candidate_run_started_r07'
FINISH = 'import.candidate_run_finished_r07'
STOP_REQUEST = 'import.candidate_stop_requested_r10c'
BLOCKED = ('started', 'cleanup_unconfirmed')
TERMINAL = ('exit_zero_unverified', 'test_exit_nonzero', 'infrastructure_error', 'timeout', 'output_limit', 'stale', 'cleanup_unconfirmed')

class CandidateRun(Base):
    __tablename__ = 'candidate_runs_r07'
    intent_id: Mapped[str] = mapped_column(ForeignKey('candidate_test_intents_r04.id'), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    task: Mapped[str] = mapped_column(String(64))
    start: Mapped[str] = mapped_column(Text)
    start_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(40))
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CandidateStop(Base):
    __tablename__ = 'candidate_stop_r10c'
    intent_id: Mapped[str] = mapped_column(ForeignKey('candidate_runs_r07.intent_id'), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))


def stop_record(db, row):
    """Durable cancellation marker, never an execution result or recovery proof."""
    entry = db.get(CandidateStop, row.intent_id)
    audits = list(db.scalars(select(AuditLog.detail).where(
        AuditLog.action == STOP_REQUEST, AuditLog.target == row.intent_id).order_by(AuditLog.id)))
    try:
        if entry is None:
            if audits: raise ValueError('missing stop record')
            return None
        p = json.loads(entry.payload)
        if (set(p) != {'protocol','intent_id','project_id','issue_id','start_fingerprint','requested_at'}
                or p['protocol'] != 'r10c-stop-v1' or p['intent_id'] != row.intent_id
                or p['project_id'] != row.project_id or p['issue_id'] != row.task
                or p['start_fingerprint'] != row.start_hash
                or type(p['requested_at']) is not int or p['requested_at'] < json.loads(row.start)['started_at']
                or canonical(p) != entry.payload or auth.digest(p) != entry.fingerprint
                or audits != [entry.fingerprint]): raise ValueError('invalid stop marker')
        return dict(p, fingerprint=entry.fingerprint)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(409, '停止请求完整性异常') from None


def audit(db, ident):
    return list(db.execute(select(AuditLog.action, AuditLog.detail).where(
        AuditLog.target == ident, AuditLog.action.in_((START, FINISH))).order_by(AuditLog.id)).all())


def read_record(db, row):
    try:
        start = json.loads(row.start)
        if (canonical(start) != row.start or auth.digest(start) != row.start_hash or
                start['intent_id'] != row.intent_id or start['project_id'] != row.project_id or
                start['issue_id'] != row.task or not HEX.fullmatch(start['claim_fingerprint']) or
                not re.fullmatch(r'[0-9a-f]{32}', start['run_token'])):
            raise ValueError('invalid start')
        expected = [(START, row.start_hash)]
        result = None
        if row.state == 'started':
            if row.result is not None or row.result_hash is not None: raise ValueError('invalid running record')
        else:
            result = json.loads(row.result)
            if (row.state not in TERMINAL or result['state'] != row.state or
                    result['start_fingerprint'] != row.start_hash or canonical(result) != row.result or
                    auth.digest(result) != row.result_hash): raise ValueError('invalid result')
            expected.append((FINISH, row.result_hash))
        if audit(db, row.intent_id) != expected: raise ValueError('run audit mismatch')
        stop = stop_record(db,row)
        if result is not None and (result.get('stop_request_fingerprint') != (stop['fingerprint'] if stop else None)
                or (stop is not None and row.state not in ('stale','cleanup_unconfirmed'))):
            raise ValueError('stop result mismatch')
        return dict(start=start, start_fingerprint=row.start_hash, state=row.state, result=result,
                    result_fingerprint=row.result_hash, stop_request=stop, acceptance_allowed=False, closed=False)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(409, '执行记录完整性异常') from None


def check_claim(db, pid, issue, ident, fingerprint, src):
    row = db.get(auth.TestIntent, ident)
    if row is None or row.project_id != pid or row.task != issue:
        raise HTTPException(404, '未找到本项目的授权')
    p = auth.load(db, row)
    receipt = auth.claim_record(db, row, p)
    if (receipt is None or receipt['fingerprint'] != fingerprint or
            auth.status(db, row, p, src) != 'claimed_not_started' or auth.now() < receipt['claimed_at']):
        raise HTTPException(409, '领取记录无效、已撤销、过期或任务失效')
    _, history, _ = history_for(db, pid, issue, p['binding'], p['baseline'])
    if history and p['revision'] != history[-1]['revision']:
        raise HTTPException(409, '不能测试过期候选版本')
    snap = db.get(PrimarySnapshot, (pid, issue, p['binding'], p['revision']))
    validate(snap, p['baseline'])
    return receipt, snap.snapshot


def check_available(db, ident):
    from .cumulative_test import ensure_idle
    ensure_idle(db)
    prior = db.get(CandidateRun, ident)
    if prior is not None:
        read_record(db, prior)
        raise HTTPException(409, '本次领取已消费，不允许重放')
    if audit(db, ident): raise HTTPException(409, '历史执行记录缺失')
    # Check both rows and start audit records, so accidental deletion cannot silently unblock.
    rows = db.scalars(select(CandidateRun)).all()
    started = set(db.scalars(select(AuditLog.target).where(AuditLog.action == START)).all())
    if started != {r.intent_id for r in rows}: raise HTTPException(409, '执行历史不完整')
    stops = list(db.scalars(select(CandidateStop.intent_id)))
    stop_audits = list(db.scalars(select(AuditLog.target).where(AuditLog.action == STOP_REQUEST)))
    if sorted(stops) != sorted(stop_audits) or not set(stops) <= started:
        raise HTTPException(409, '停止请求历史不完整')
    for r in rows:
        read_record(db, r)
        if r.state in BLOCKED: raise HTTPException(409, '存在未确认结束或清理的执行，须人工排查')


def reserve(pid, issue, ident, fingerprint):
    src = sources(pid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        receipt, raw = check_claim(db, pid, issue, ident, fingerprint, src)
        check_available(db, ident)
        start = dict(protocol='r07-local-run-v1', intent_id=ident, project_id=pid, issue_id=issue,
                     claim_fingerprint=fingerprint, revision=receipt['plan']['revision'],
                     policy=receipt['plan']['policy'], run_token=secrets.token_hex(16), started_at=auth.now())
        digest = auth.digest(start)
        db.add(CandidateRun(intent_id=ident, project_id=pid, task=issue, start=canonical(start),
                            start_hash=digest, state='started'))
        db.add(AuditLog(action=START, target=ident, detail=digest))
        db.commit()
        return start, raw


def fresh(start):
    _legacy_guard()
    src = sources(start['project_id'])
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row = db.get(CandidateRun, start['intent_id'])
        if row is None or read_record(db, row)['start'] != start or row.state != 'started':
            raise HTTPException(409, '执行记录失效')
        if stop_record(db,row) is not None: raise HTTPException(409, '执行已请求停止')
        check_claim(db, start['project_id'], start['issue_id'], start['intent_id'], start['claim_fingerprint'], src)
        if auth.now() < start['started_at']: raise HTTPException(409, '时钟回拨')


def finish(start, result):
    # A crash before this commit deliberately leaves a consumed, unresolved run.
    try:
        _legacy_guard()
        src = sources(start['project_id'])
    except Exception:
        src = None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row = db.get(CandidateRun, start['intent_id'])
        if row is None or row.state != 'started' or read_record(db, row)['start'] != start:
            raise HTTPException(409, '执行记录失效')
        try:
            if src is None or auth.now() < start['started_at']: raise ValueError('source unavailable or clock rollback')
            check_claim(db, start['project_id'], start['issue_id'], start['intent_id'], start['claim_fingerprint'], src)
        except Exception:
            if result['state'] != 'cleanup_unconfirmed': result = dict(result, state='stale')
        stop = stop_record(db,row)
        if stop is not None:
            result = dict(result, stop_request_fingerprint=stop['fingerprint'])
            if result['state'] != 'cleanup_unconfirmed': result['state'] = 'stale'
        result = dict(result, start_fingerprint=row.start_hash, finished_at=auth.now(),
                      evidence_kind='candidate_controlled_exit_only', acceptance_allowed=False,
                      closed=False, output_retention=('diagnostic_tail_hash_and_fixed_labels_only'
                          if 'diagnostic_signals' in result else 'diagnostic_tail_hash_only'))
        row.state = result['state']; row.result = canonical(result); row.result_hash = auth.digest(result)
        db.add(AuditLog(action=FINISH, target=row.intent_id, detail=row.result_hash))
        db.commit()
        return result


def stage(raw, destination):
    inventory(raw)
    destination.mkdir(mode=0o755)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for info in z.infolist():
            if info.is_dir(): continue
            # Extra portable-name restriction for Windows extraction and Docker bind mounting.
            if any(ord(c) < 32 or c in '<>"|?*' for c in info.filename): raise ValueError('unsafe portable path')
            target = destination.joinpath(*info.filename.split('/'))
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.resolve().is_relative_to(destination.resolve()): raise ValueError('unsafe path')
            with target.open('xb') as out: out.write(z.read(info))
            target.chmod(0o644)


class LocalDocker:
    """Only a local daemon; no pull, no shell, no user-specified command or mount."""
    def __init__(self, directory):
        executable = shutil.which('docker')
        if not executable: raise ValueError('Docker CLI missing')
        self.directory = directory
        config = directory / 'docker-config'; config.mkdir()
        host = 'npipe:////./pipe/docker_engine' if os.name == 'nt' else 'unix:///var/run/docker.sock'
        self.prefix = [str(Path(executable).resolve()), '--host', host, '--config', str(config)]
        # Avoid inherited remote contexts, credentials and proxy configuration.
        self.env = {k:v for k,v in os.environ.items() if not k.upper().startswith('DOCKER_') and not k.upper().endswith('_PROXY')}

    def call(self, args, timeout=10):
        return run_bounded(self.prefix + args, cwd=self.directory, timeout=timeout, env=self.env)

    def checked(self, args):
        result = self.call(args)
        if result.returncode != 0: raise ValueError('Docker control command failed')
        return result.stdout.strip()

    def preflight(self, policy):
        if self.checked(['info','--format','{{.OSType}}']) != 'linux': raise ValueError('Linux container engine required')
        data = json.loads(self.checked(['image','inspect','--format','{{json .}}',policy['image_id']]))
        if data['Id'] != policy['image_id'] or data['Os'] != 'linux' or data['Config'].get('Volumes'):
            raise ValueError('image mismatch or declared volumes')

    def create_args(self, start, directory):
        p = start['policy']; source = str(directory.resolve())
        if any(c in source for c in ',"\n\r'): raise ValueError('unsupported mount path')
        return ['create','--pull=never','--name','udf-r07-'+start['run_token'],
                '--label','udf.r07.run='+start['run_token'],'--network=none','--read-only',
                '--user',f"{p['uid']}:{p['gid']}",'--cap-drop=ALL','--security-opt=no-new-privileges:true',
                '--memory',f"{p['memory_mib']}m",'--memory-swap',f"{p['memory_mib']}m",'--cpus',str(p['cpu']),
                '--pids-limit',str(p['pids']),'--ipc=none','--no-healthcheck','--log-driver=none',
                '--tmpfs',f"/tmp:rw,noexec,nosuid,nodev,size={p['tmpfs_mib']}m,mode=1777",
                '--mount',f'type=bind,src={source},dst=/workspace,readonly', '--workdir','/workspace',
                '--entrypoint',p['argv'][0],p['image_id'],*p['argv'][1:]]

    def create(self, start, directory):
        ident = self.checked(self.create_args(start, directory))
        if not HEX.fullmatch(ident): raise ValueError('invalid Docker container identity')
        return ident

    def verify_container(self, start, ident, directory):
        # Compare daemon-reported container configuration before executing any candidate code.
        p = start['policy']
        d = json.loads(self.checked(['container','inspect','--format','{{json .}}',ident]))
        h,c = d['HostConfig'],d['Config']
        expected = dict(NetworkMode='none',ReadonlyRootfs=True,Privileged=False,IpcMode='none',
                        Memory=p['memory_mib']*1024**2,MemorySwap=p['memory_mib']*1024**2,
                        NanoCpus=p['cpu']*10**9,PidsLimit=p['pids'])
        if (d['Id'] != ident or d['Image'] != p['image_id'] or d['State']['Status'] != 'created'
                or d['Name'] != '/udf-r07-'+start['run_token']
                or c['Labels'].get('udf.r07.run') != start['run_token']
                or c['User'] != f"{p['uid']}:{p['gid']}" or c['Entrypoint'] != p['argv'][:1]
                or c['Cmd'] != p['argv'][1:] or c['WorkingDir'] != '/workspace'
                or c.get('Healthcheck',{}).get('Test') != ['NONE']
                or any(h.get(k) != v for k,v in expected.items())
                or h.get('CapDrop') != ['ALL'] or h.get('CapAdd')
                or not any(v in ('no-new-privileges','no-new-privileges:true','no-new-privileges=true') for v in (h.get('SecurityOpt') or []))
                or any(h.get(k) for k in ('Devices','DeviceRequests','GroupAdd','Binds','VolumesFrom'))
                or h.get('PidMode') == 'host' or h.get('UTSMode') == 'host'
                or h.get('LogConfig',{}).get('Type') != 'none'
                or h.get('RestartPolicy',{}).get('Name') not in ('no','')):
            raise ValueError('daemon container configuration mismatch')
        tmpfs = h.get('Tmpfs') or {}
        if set(tmpfs) != {'/tmp'} or not {'rw','noexec','nosuid','nodev',f"size={p['tmpfs_mib']}m",'mode=1777'} <= set(tmpfs['/tmp'].split(',')):
            raise ValueError('tmpfs configuration mismatch')
        mounts = d['Mounts']; bind = [m for m in mounts if m.get('Type')=='bind']
        if (len(bind)!=1 or bind[0].get('Destination')!='/workspace' or bind[0].get('RW') is not False
                or any(m.get('Type')!='bind' and not (m.get('Type')=='tmpfs' and m.get('Destination')=='/tmp') for m in mounts)
                or (os.name!='nt' and bind[0].get('Source') != str(directory.resolve()))):
            raise ValueError('mount configuration mismatch')

    def cleanup(self, start, ident):
        # Only remove the unique labeled container belonging to this run; never prune.
        args = ['container','ls','--all','--no-trunc','--filter','label=udf.r07.run='+start['run_token'],'--format','{{.ID}}']
        try:
            found = self.checked(args).splitlines()
            if len(found)>1 or any(not HEX.fullmatch(x) for x in found): return False
            if found:
                if ident is not None and found != [ident]: return False
                d = json.loads(self.checked(['container','inspect','--format','{{json .}}',found[0]]))
                if (d['Id'] != found[0] or d['Name'] != '/udf-r07-'+start['run_token']
                        or d['Image'] != start['policy']['image_id']
                        or d['Config']['Labels'].get('udf.r07.run') != start['run_token']): return False
                if self.checked(args).splitlines() != found: return False
                self.checked(['container','rm','--force',found[0]])
            return self.checked(args) == ''
        except Exception: return False

    def execute(self, ident, timeout):
        result = self.call(['container','start','--attach',ident],timeout=timeout)
        # Candidate can print fake pytest results. Verify process exit separately.
        data = json.loads(self.checked(['container','inspect','--format','{{json .State}}',ident]))
        if data.get('Status') != 'exited' or type(data.get('ExitCode')) is not int or result.returncode != data['ExitCode'] or data.get('OOMKilled') or data.get('Error'):
            raise ValueError('container exit status unverified')
        return result


def run(pid, issue, ident, fingerprint):
    if os.getenv('UDF_ENABLE_R07_LOCAL_RUNNER') != '1': raise ValueError('R07 local runner disabled')
    if not all(isinstance(v,str) and HEX.fullmatch(v) for v in (issue, ident, fingerprint)): raise ValueError('invalid identity')
    _legacy_guard()
    # Verify Docker before consuming approval. No code runs in preflight.
    src = sources(pid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        receipt, _ = check_claim(db,pid,issue,ident,fingerprint,src)
        check_available(db,ident)
    with tempfile.TemporaryDirectory(prefix='udf-r07-') as tmp:
        directory = Path(tmp); docker = LocalDocker(directory)
        docker.preflight(receipt['plan']['policy'])
        start, raw = reserve(pid,issue,ident,fingerprint)
        return finish(start, execute_snapshot(docker, directory, start, raw, fresh))


def execute_snapshot(docker, directory, start, raw, check_fresh, *, observe_full_output=False):
    """Shared isolation mechanism; caller owns authorization and persisted lifecycle."""
    result = dict(state='infrastructure_error', exit_code=None, diagnostic_tail_sha256=None,
                  diagnostic_tail_bytes=0, cleanup_confirmed=False)
    container = None; create_attempted = False; create_uncertain = False
    try:
        stage(raw,directory/'candidate')
        check_fresh(start)
        create_attempted = True; create_uncertain = True
        container = docker.create(start,directory/'candidate'); create_uncertain = False
        docker.verify_container(start,container,directory/'candidate')
        check_fresh(start)
        completed = docker.execute(container,start['policy']['timeout_seconds'])
        from .run_diagnostics import signals
        output = completed.stdout.encode('utf-8',errors='replace')
        if observe_full_output:
            # Never infer complete output from the diagnostic tail.
            result['full_output'] = completed.full_output
        result.update(state='exit_zero_unverified' if completed.returncode == 0 else 'test_exit_nonzero',
                      exit_code=completed.returncode, diagnostic_tail_sha256=sha(output), diagnostic_tail_bytes=len(output), diagnostic_signals=signals(completed.stdout))
    except subprocess.TimeoutExpired: result['state']='timeout'
    except RunnerOutputLimit: result['state']='output_limit'
    except HTTPException: result['state']='stale'
    except Exception: result['state']='infrastructure_error'
    finally:
        # Create may have timed out before daemon acknowledged it. No auto-resume in that case.
        clean = not create_attempted or docker.cleanup(start,container)
        result['cleanup_confirmed'] = bool(clean and not create_uncertain)
        if not result['cleanup_confirmed']: result['state']='cleanup_unconfirmed'
    return result


@router.get('/{pid}/remediation-tasks/{issue}/workspace-authorization/{grant_id}/run-result')
def run_result(pid:int, issue:str, grant_id:str):
    with SessionLocal() as db:
        row = db.get(CandidateRun, grant_id)
        if row is None or row.project_id != pid or row.task != issue: raise HTTPException(404,'未找到执行记录')
        return read_record(db,row)


@router.get('/{pid}/remediation-tasks/{issue}/workspace-authorization/{grant_id}/run-diagnosis')
def run_diagnosis(pid:int, issue:str, grant_id:str):
    from .run_diagnostics import report
    return report(pid,issue,grant_id)

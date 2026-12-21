"""R08B: durable per-issue pause/epoch gate. No execution or acceptance."""
import json
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..project_import import canonical
from .workspace import sha

router = APIRouter(prefix='/api/project-inspection/projects')
PATH = '/{pid}/remediation-tasks/{issue}/control'
ACTION = 'import.remediation_control_r08b'
MAX_EVENTS = 100

class Control(Base):
    __tablename__ = 'remediation_control_r08b'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    issue: Mapped[str] = mapped_column(String(64), primary_key=True)
    history: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: str = Field(pattern='^(pause|resume)$')
    fingerprint: str = Field(pattern='^[0-9a-f]{64}$')
    confirmed: bool


def digest(pid, issue, history):
    return sha(canonical(['r08b-control-v1',pid,issue,history]).encode())


def state(db,pid,issue):
    row=db.get(Control,(pid,issue))
    target=f'{pid}:{issue}'
    audits=db.scalars(select(AuditLog.detail).where(AuditLog.action==ACTION,AuditLog.target==target).order_by(AuditLog.id)).all()
    try:
        history=[] if row is None else json.loads(row.history)
        if not isinstance(history,list) or len(history)>MAX_EVENTS or (row is not None and not history): raise ValueError()
        if history != ['pause' if i%2==0 else 'resume' for i in range(len(history))]: raise ValueError()
        fp=digest(pid,issue,history)
        if row is not None and (row.history!=canonical(history) or row.fingerprint!=fp): raise ValueError()
        if list(audits)!=[digest(pid,issue,history[:i+1]) for i in range(len(history))]: raise ValueError()
        return dict(epoch=len(history),paused=bool(len(history)%2),fingerprint=fp,history=history)
    except (ValueError,TypeError,KeyError): raise HTTPException(409,'整改控制历史完整性异常') from None


def active_epoch(db,pid,issue):
    s=state(db,pid,issue)
    if s['paused']: raise HTTPException(409,'整改已暂停，等待人工接管')
    return s['epoch']


def bind_approval(value,epoch):
    return sha(canonical(['r08b',value,epoch]).encode()) if epoch else value


def current_task(db,pid,issue,src):
    from ..import_tasks import list_tasks_in_session
    from .snapshot_records import BoundReview
    rows=list_tasks_in_session(db,pid,src)['tasks']
    return BoundReview(pid,rows,src[1]).binding(str(pid),issue,'owner')


def no_unresolved(db,pid,issue):
    from .cumulative_test import ensure_idle
    ensure_idle(db)
    from .isolated_runner import CandidateRun, BLOCKED, read_record, START
    from .repair_records import ModelAttempt, load
    rows=db.scalars(select(CandidateRun)).all()
    starts=db.scalars(select(AuditLog.target).where(AuditLog.action==START)).all()
    if len(starts)!=len(rows) or set(starts)!={r.intent_id for r in rows}: raise HTTPException(409,'执行历史不完整')
    for r in rows:
        read_record(db,r)
        if r.state in BLOCKED: raise HTTPException(409,'存在未确认结束的执行，禁止恢复')
    models=db.scalars(select(ModelAttempt).where(ModelAttempt.project_id==pid)).all()
    audits=db.scalars(select(AuditLog.detail).where(AuditLog.action=='import.repair_model_preview_r06c',AuditLog.target==str(pid))).all()
    if sorted(audits)!=sorted(r.fingerprint for r in models): raise HTTPException(409,'模型历史不完整')
    for r in models:
        load(db,pid,r.issue,r.id)
        if r.issue==issue and r.state=='reserved': raise HTTPException(409,'模型调用未确认结束，禁止恢复')


def operation(pid,issue,decision=None):
    from ..import_tasks import sources
    from .route_guards import _legacy_guard, _map_error
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            binding,baseline=current_task(db,pid,issue,src)
            s=state(db,pid,issue)
            # Bind the transition confirmation to both current task and control generation.
            fp=sha(canonical([binding,s['fingerprint']]).encode())
            if decision is not None:
                if decision.confirmed is not True or decision.fingerprint!=fp: raise HTTPException(409,'控制审批已失效')
                if decision.action!=('resume' if s['paused'] else 'pause'): raise HTTPException(409,'无效状态转换')
                if len(s['history'])>=MAX_EVENTS: raise HTTPException(409,'控制历史达到上限')
                if decision.action=='resume': no_unresolved(db,pid,issue)
                history=s['history']+[decision.action];f=digest(pid,issue,history)
                row=db.get(Control,(pid,issue))
                if row is None: db.add(Control(project_id=pid,issue=issue,history=canonical(history),fingerprint=f))
                else: row.history=canonical(history);row.fingerprint=f
                db.add(AuditLog(action=ACTION,target=f'{pid}:{issue}',detail=f));db.commit()
                s=state(db,pid,issue);fp=sha(canonical([binding,s['fingerprint']]).encode())
            return dict(**s,approval=fp,binding=binding,baseline=baseline,execution_allowed=False,acceptance_allowed=False,closed=False,hard_stop=False)
    except Exception as exc: _map_error(exc)

@router.get(PATH)
def get_control(pid:int,issue:str): return operation(pid,issue)

@router.post(PATH)
def transition(pid:int,issue:str,decision:Decision): return operation(pid,issue,decision)


def guard_standalone_save(db,pid,issue,binding,baseline):
    from .iteration_history import history_for
    _,history,_=history_for(db,pid,issue,binding,baseline)
    if history: raise HTTPException(409,'已有连续迭代链，须在当前父版本上保存，不允许另建独立快照')


def quality_report(pid,issue):
    """Static review gate; only reports blockers, never declares acceptance."""
    from pathlib import PurePosixPath
    from ..import_tasks import sources
    from .route_guards import _legacy_guard, _map_error
    from .snapshot_records import PrimarySnapshot, validate
    from .iteration_history import history_for
    from .workspace import inventory
    from .isolated_runner import CandidateRun, START, read_record
    from .run_diagnostics import report_in_session
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            binding,baseline=current_task(db,pid,issue,src)
            control=state(db,pid,issue)
            _,history,_=history_for(db,pid,issue,binding,baseline)
            snapshots=db.scalars(select(PrimarySnapshot).where(PrimarySnapshot.project_id==pid,PrimarySnapshot.task==issue,PrimarySnapshot.binding==binding)).all()
            for row in snapshots: validate(row,baseline)
            head=history[-1]['revision'] if history else (snapshots[0].revision if len(snapshots)==1 else None)
            blockers=['independent_acceptance_not_available']
            if control['paused']: blockers.append('paused')
            if head is None: blockers.append('missing_or_ambiguous_candidate')
            def test_path(path):
                p=PurePosixPath(path); n=p.name.lower()
                return ('tests' in [x.lower() for x in p.parts[:-1]] or n.startswith('test_') or n.endswith('_test.py') or n in {'conftest.py','pytest.ini','pyproject.toml','setup.cfg','tox.ini'})
            base=inventory(src[1]); cand=inventory(next(r.snapshot for r in snapshots if r.revision==head)) if head else {}
            changes={k:('added' if k not in base else 'deleted' if k not in cand else 'changed') for k in sorted(base.keys()|cand.keys()) if test_path(k) and base.get(k)!=cand.get(k)} if head else {}
            if changes: blockers.append('test_or_test_config_changed_requires_review')
            if not any(test_path(k) and k.endswith('.py') and PurePosixPath(k).name!='conftest.py' for k in base): blockers.append('no_baseline_test_file_detected')
            rows=db.scalars(select(CandidateRun)).all()
            starts=db.scalars(select(AuditLog.target).where(AuditLog.action==START).order_by(AuditLog.id)).all()
            if len(starts)!=len(rows) or set(starts)!={r.intent_id for r in rows}: raise HTTPException(409,'执行历史不完整')
            for r in rows: read_record(db,r)
            task_runs={r.intent_id for r in rows if r.project_id==pid and r.task==issue}
            latest=next((i for i in reversed(starts) if i in task_runs),None)
            report=report_in_session(db,pid,issue,latest,src) if latest else None
            if not report or report['revision']!=head or not report['current_version_verified'] or report['authorization_revoked']: blockers.append('no_current_test_evidence')
            elif report['state']!='exit_zero_unverified' or not report['cleanup_confirmed']: blockers.append('latest_run_not_clean_zero_exit')
            out=dict(protocol='r08b-quality-precheck-v1',project_id=pid,issue_id=issue,binding=binding,baseline=baseline,head=head,
                     control_epoch=control['epoch'],test_file_changes=changes,latest_diagnosis=report,blockers=blockers,
                     independent_test_verified=False,acceptance_allowed=False,execution_allowed=False,closed=False)
            return dict(out,fingerprint=sha(canonical(out).encode()))
    except Exception as exc: _map_error(exc)

@router.get(PATH+'/quality')
def quality(pid:int,issue:str): return quality_report(pid,issue)

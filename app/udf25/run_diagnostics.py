"""R07B: bounded, untrusted signals and review-only run diagnosis.
No model call, recovery unlock, execution, or acceptance evidence.
"""
import re
from fastapi import HTTPException
from sqlalchemy import text, select
from ..db import SessionLocal
from ..import_tasks import sources
from . import authorization as auth
from .iteration_history import history_for
from .snapshot_records import PrimarySnapshot, validate
from .route_guards import _legacy_guard

# Fixed vocabulary only; never retain matched strings, paths, or raw output.
PATTERNS = {
    'assertion_signal': r'(?m)^\s*(?:E\s+)?AssertionError\b',
    'import_signal': r'(?m)^\s*(?:E\s+)?(?:ModuleNotFoundError|ImportError)\b',
    'syntax_signal': r'(?m)^\s*(?:E\s+)?(?:SyntaxError|IndentationError)\b',
    'permission_signal': r'(?m)^\s*(?:E\s+)?PermissionError\b',
    'resource_signal': r'(?m)^\s*(?:E\s+)?MemoryError\b',
    'collection_signal': r'(?m)^\s*ERROR collecting\b',
    'type_signal': r'(?m)^\s*(?:E\s+)?TypeError\b',
    'value_signal': r'(?m)^\s*(?:E\s+)?ValueError\b',
}

def signals(output):
    tail = output[-12000:]
    return sorted(k for k, pattern in PATTERNS.items() if re.search(pattern, tail))


def checked_signals(result):
    if 'diagnostic_signals' not in result:
        return [], 'legacy_hash_only'
    tags = result['diagnostic_signals']
    if (not isinstance(tags,list) or len(tags)>len(PATTERNS) or
        any(not isinstance(v,str) or v not in PATTERNS for v in tags) or tags != sorted(set(tags))):
        raise HTTPException(409,'诊断信号完整性异常')
    return tags, 'candidate_controlled_tail_labels_only'


def classify(state, code):
    if state in ('started','cleanup_unconfirmed'):
        return 'unresolved_execution', 'inspect_local_runner_and_container_do_not_retry'
    if state=='stale': return 'stale_result', 'review_current_task_and_version'
    if state=='timeout': return 'execution_timeout', 'inspect_resources_and_timeout'
    if state=='output_limit': return 'output_limit', 'inspect_output_behavior'
    if state=='infrastructure_error': return 'infrastructure_unknown', 'inspect_local_environment'
    if state=='exit_zero_unverified': return 'zero_exit_unverified', 'independent_acceptance_required'
    if state=='test_exit_nonzero':
        return {1:('test_failure_possible','review_test_assertions_and_selected_source'),
                2:('interrupted_or_collection_possible','review_collection_and_environment'),
                3:('pytest_internal_error_possible','review_test_environment'),
                4:('pytest_usage_error_possible','review_test_configuration'),
                5:('no_tests_possible','review_test_discovery')}.get(code,('nonzero_exit_unknown','review_execution_evidence'))
    raise HTTPException(409,'未知执行状态')


def bound_record(db,pid,issue,grant):
    from .isolated_runner import CandidateRun, read_record
    row=db.get(CandidateRun,grant)
    if row is None or row.project_id!=pid or row.task!=issue:
        raise HTTPException(404,'未找到本任务执行记录')
    record=read_record(db,row)
    intent=db.get(auth.TestIntent,grant)
    if intent is None or intent.project_id!=pid or intent.task!=issue:
        raise HTTPException(409,'执行授权来源缺失')
    plan=auth.load(db,intent)
    claim=auth.claim_record(db,intent,plan)
    start=record['start']
    if (claim is None or claim['fingerprint']!=start['claim_fingerprint'] or
        claim['plan']['revision']!=start['revision'] or claim['plan']['policy']!=start['policy'] or
        type(start.get('started_at')) is not int or not claim['claimed_at']<=start['started_at']<plan['expires_at']):
        raise HTTPException(409,'执行与领取记录不一致')
    return record,intent,plan


def report(pid,issue,grant):
    # History may remain readable even if the task is no longer current.
    with SessionLocal() as db:
        record,_,_=bound_record(db,pid,issue,grant)
    try:
        _legacy_guard(); src=sources(pid)
    except (HTTPException,ValueError):
        src=None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        return report_in_session(db,pid,issue,grant,src)


def report_in_session(db,pid,issue,grant,src):
    """Caller owns the transaction; no nested SQLite write lock."""
    record,intent,plan=bound_record(db,pid,issue,grant)
    start=record['start']; result=record['result'] or {}; state=record['state']
    tags,retention=checked_signals(result)
    code=result.get('exit_code')
    if code is not None and type(code) is not int: raise HTTPException(409,'无效退出状态')
    category,action=classify(state,code)
    current=False
    if src is not None:
        try:
            binding,baseline=auth.current(db,pid,issue,src,plan['revision'])
            _,history,_=history_for(db,pid,issue,binding,baseline)
            if history:
                head_ok=history[-1]['revision']==plan['revision']
            else:
                # With no registered chain, multiple standalone candidates are ambiguous.
                revisions=db.scalars(select(PrimarySnapshot.revision).where(
                    PrimarySnapshot.project_id==pid,PrimarySnapshot.task==issue,
                    PrimarySnapshot.binding==binding)).all()
                head_ok=revisions==[plan['revision']]
            from .remediation_control import state as control_state
            control=control_state(db,pid,issue)
            current=(binding,baseline)==(plan['binding'],plan['baseline']) and head_ok and not control['paused'] and control['epoch']==plan.get('control_epoch',0)
        except (HTTPException,ValueError):
            current=False
    cleanup=result.get('cleanup_confirmed') is True
    eligible=(state=='test_exit_nonzero' and code==1 and cleanup and current and intent.state!='revoked')
    # All advice is deterministic. Exit codes and labels are candidate controlled.
    data=dict(protocol='r07b-diagnostic-v1', project_id=pid, issue_id=issue,
              intent_id=grant, revision=start['revision'], start_fingerprint=record['start_fingerprint'],
              result_fingerprint=record['result_fingerprint'], state=state, exit_code=code,
              category=category, recommended_action=action, diagnostic_signals=tags,
              retention=retention, diagnostic_tail_sha256=result.get('diagnostic_tail_sha256'),
              current_version_verified=current, authorization_revoked=intent.state=='revoked',
              cleanup_confirmed=cleanup, manual_diagnosis_candidate=eligible,
              root_cause_verified=False, candidate_controlled=True, model_called=False,
              retry_allowed=False, execution_allowed=False, acceptance_allowed=False, closed=False)
    return dict(data, fingerprint=auth.digest(data))

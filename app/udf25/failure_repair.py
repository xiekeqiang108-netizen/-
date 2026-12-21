"""R08 evidence-gated model draft planning, not an autonomous execution loop."""
from fastapi import HTTPException
from sqlalchemy import select
from ..models import AuditLog
from .run_diagnostics import report_in_session

MAX_ATTEMPTS = 5
MAX_SAME_SIGNAL = 2


def evidence(db,pid,issue,src,parent,grant,fingerprint):
    from .isolated_runner import CandidateRun, START, read_record
    if not parent or not grant or not fingerprint:
        raise HTTPException(409,'必须绑定当前父版本与失败报告')
    report=report_in_session(db,pid,issue,grant,src)
    if (report['fingerprint']!=fingerprint or report['revision']!=parent or
            not report['manual_diagnosis_candidate'] or report['retention']!='candidate_controlled_tail_labels_only'):
        raise HTTPException(409,'失败证据失效或不符合修复条件')
    # A newer run for the same task supersedes the old diagnosis, even if unresolved.
    rows=db.scalars(select(CandidateRun).where(CandidateRun.project_id==pid,CandidateRun.task==issue)).all()
    ids={row.intent_id for row in rows}
    all_ids=set(db.scalars(select(CandidateRun.intent_id)).all())
    start_ids=db.scalars(select(AuditLog.target).where(AuditLog.action==START)).all()
    if set(start_ids)!=all_ids or len(start_ids)!=len(all_ids):
        raise HTTPException(409,'执行历史不完整')
    for row in rows: read_record(db,row)
    starts=db.execute(select(AuditLog.target,AuditLog.id).where(AuditLog.action==START,AuditLog.target.in_(ids)).order_by(AuditLog.id)).all()
    if not starts or len(starts)!=len(ids) or starts[-1][0]!=grant:
        raise HTTPException(409,'必须使用本任务最新执行证据')
    return dict(intent_id=grant, fingerprint=fingerprint, revision=parent,
                result_fingerprint=report['result_fingerprint'], category=report['category'],
                diagnostic_signals=report['diagnostic_signals'], candidate_controlled=True,
                root_cause_verified=False)


def budget(db,pid,issue,ev):
    from .repair_records import ModelAttempt, load
    project_rows=db.scalars(select(ModelAttempt).where(ModelAttempt.project_id==pid)).all()
    recorded=db.scalars(select(AuditLog.detail).where(AuditLog.target==str(pid),AuditLog.action=='import.repair_model_preview_r06c')).all()
    if sorted(recorded)!=sorted(r.fingerprint for r in project_rows):
        raise HTTPException(409,'模型调用历史不完整，须人工复核')
    rows=[r for r in project_rows if r.issue==issue]
    used=[]
    for r in rows:
        row,plan=load(db,pid,issue,r.id)
        if row.reserved_at is not None and 'failure_evidence' in plan:
            used.append(plan['failure_evidence'])
    if any(e['intent_id']==ev['intent_id'] for e in used):
        raise HTTPException(409,'此失败证据已用于一次模型尝试；禁止重放')
    if len(used)>=MAX_ATTEMPTS:
        raise HTTPException(409,f'本任务失败驱动模型尝试已达{MAX_ATTEMPTS}次，须人工接管')
    sig=lambda e:(e['category'],e['diagnostic_signals'])
    if sum(sig(e)==sig(ev) for e in used)>=MAX_SAME_SIGNAL:
        raise HTTPException(409,'同类失败信号已出现两次模型尝试，须人工排查（不代表相同根因）')
    return dict(used=len(used),remaining=MAX_ATTEMPTS-len(used),same_signal_limit=MAX_SAME_SIGNAL)

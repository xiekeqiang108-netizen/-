"""R12B: evidence-bound, owner-selected repair of a cumulative candidate.
No automatic issue creation, model dispatch, execution, or production acceptance.
"""
import json
from pathlib import PurePosixPath
from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text
from ..db import SessionLocal
from ..models import AuditLog
from ..import_tasks import list_tasks_in_session
from . import cumulative_test as ct, integration_review as ir, new_project_draft as nd
from .workspace import inventory
from .iteration import resolve_parent

router = APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/cumulative-tests')
MAX_ATTEMPTS = 5
MAX_SAME_SIGNAL = 2


def fail(message):
    raise HTTPException(409,message)


def production_path(path):
    p=PurePosixPath(path.lower())
    return (p.suffix=='.py' and not any(x in ('test','tests','testing') for x in p.parts[:-1])
            and p.name not in ('conftest.py','test.py','tests.py','pytest_plugins.py') and not p.name.startswith('test_') and not p.name.endswith('_test.py'))


def latest_failure(db,pid,iid,src,ident,fingerprint,allowed_attempt=None):
    ct.runner.check_available(db,'')
    original,_,req,_=ir.source(db,pid,iid,True)
    h=ir.existing(db,pid,iid,original,req)
    if not h: fail('缺少有效整改移交')
    scope,raw=ct.current(db,pid,iid,(h,src),allowed_attempt=allowed_attempt)
    executed=[]
    for row,events in ct.all_rows(db):
        if row.project_id!=pid or row.interview_id!=iid or len(events)<3 or events[2]['event']!='started': continue
        seq=db.scalars(select(AuditLog.id).where(AuditLog.action==ct.ACTION,AuditLog.target==row.id,
                        AuditLog.detail==nd.digest(events[:3]))).all()
        if len(seq)!=1: fail('执行顺序审计异常')
        executed.append((seq[0],row,events))
    if not executed: fail('没有实际开始的累计测试记录')
    _,row,ev=max(executed,key=lambda x:x[0])
    result=ev[-1].get('result')
    if ('oracle' in ev[0]['plan'] or row.id!=ident or row.fingerprint!=fingerprint or ev[-1]['event']!='finished'
        or ev[0]['plan']['scope']!=scope or not result or result['state']!='test_exit_nonzero'
        or type(result['exit_code']) is not int or result['exit_code']!=1 or not result['cleanup_confirmed']):
        fail('仅接受最新、当前版本、已确认清理的退出码1失败证据')
    signals,retention=ct.checked_signals(result)
    if retention!='candidate_controlled_tail_labels_only': fail('缺少固定诊断信号记录')
    return h,scope,raw,dict(test_id=ident,test_fingerprint=fingerprint,source_project_id=pid,interview_id=iid,
        cumulative_revision=scope['revision'],result_fingerprint=nd.digest(result),signals=signals,
        candidate_controlled=True,root_cause_verified=False)


def evidence(db,target,issue,src,parent,paths,ident,fingerprint,allowed_attempt=None):
    links=db.scalars(select(ir.Handoff).where(ir.Handoff.imported_id==target)).all()
    if len(links)!=1 or not parent: fail('需要唯一移交来源和当前整改父版本')
    link=links[0]
    h,scope,raw,ev=latest_failure(db,link.project_id,link.interview_id,src,ident,fingerprint,allowed_attempt)
    if h['imported_project_id']!=target: fail('整改来源不匹配')
    task=next((t for t in scope['tasks'] if t['issue']==issue),None)
    if not task or task['repair_revision']!=parent: fail('仅允许当前唯一整改父版本')
    local=inventory(resolve_parent(db,target,issue,src,parent)); full=inventory(raw)
    if not paths or any(not production_path(p) or p not in local or local[p]!=full.get(p) for p in paths):
        fail('所选业务Python文件必须与当前累计源码一致；测试文件或冲突文件禁止使用')
    return {**ev,'target_project_id':target,'issue':issue,'parent_revision':parent,'paths':sorted(paths)}


def budget(db,target,ev):
    from .repair_records import ModelAttempt,load
    rows=db.scalars(select(ModelAttempt).where(ModelAttempt.project_id==target)).all()
    audits=db.scalars(select(AuditLog.detail).where(AuditLog.action=='import.repair_model_preview_r06c',AuditLog.target==str(target))).all()
    if sorted(audits)!=sorted(r.fingerprint for r in rows): fail('模型历史缺失，禁止继续')
    used=[]
    for r in rows:
        row,plan=load(db,target,r.issue,r.id)
        item=plan.get('cumulative_failure_evidence')
        if row.reserved_at is not None and item is not None and item['interview_id']==ev['interview_id']:
            used.append(item)
    if any(x['test_id']==ev['test_id'] for x in used): fail('整包失败证据已用于一次模型尝试')
    if len(used)>=MAX_ATTEMPTS: fail('整包失败驱动调用已达上限，须人工接管')
    if sum(x['signals']==ev['signals'] for x in used)>=MAX_SAME_SIGNAL: fail('同类失败信号已尝试两次，须人工排查')
    return dict(used=len(used),remaining=MAX_ATTEMPTS-len(used),same_signal_limit=MAX_SAME_SIGNAL)


@router.get('/{ident}/repair-options')
@ct.guarded
def options(pid:int,iid:int,ident:nd.Hash):
    h,src=ct.source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row,_=ct.get_row(db,pid,iid,ident)
        _,scope,raw,ev=latest_failure(db,pid,iid,src,ident,row.fingerprint)
        target=h['imported_project_id']; full=inventory(raw); choices=[]
        issues={t['plan']['issue']['issue_id']:t['plan']['issue'] for t in list_tasks_in_session(db,target,src)['tasks'] if t['current']}
        for t in scope['tasks']:
            parent=t['repair_revision']
            if not parent: continue
            try: local=inventory(resolve_parent(db,target,t['issue'],src,parent))
            except (ValueError,HTTPException): continue
            paths=sorted(p for p in local if production_path(p) and local[p]==full.get(p))
            if paths:
                issue=issues[t['issue']]
                choices.append(dict(issue=t['issue'],issue_code=issue['code'],issue_path=issue['path'],parent_revision=parent,paths=paths))
        try: limits=budget(db,target,ev); blocker=None
        except HTTPException as e: limits=None;blocker=e.detail
        return dict(evidence=ev,target_project_id=target,choices=choices,budget=limits,blocker=blocker,
                    manual_selection_required=True,automatic_task_creation=False,**ct.FLAGS)

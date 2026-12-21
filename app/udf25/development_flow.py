"""R12: derived, read-only orchestration of existing development gates.
No scheduler, model dispatch, writes, test execution, or new approval authority.
"""
import json
import threading
import zipfile
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from ..db import SessionLocal
from ..models import Project, AuditLog
from ..interview import Interview, hash_body, report
from ..import_issues import blocked, ImportIssueLedger
from ..import_tasks import sources, context, list_tasks_in_session
from . import (new_project_draft as nd, new_project_model as nm,
               modular_generation as mg, integration_review as ir,
               revision_merge as rm, cumulative_test as ct,
               independent_acceptance as ia, isolated_runner as runner)
from .snapshot_records import PrimarySnapshot
from .remediation_control import state, no_unresolved
from .route_guards import _legacy_guard
from .workspace import sha, inventory

router = APIRouter(prefix='/api/v91/projects/{pid}/development-flow')
FLAGS = dict(advisory_only=True, automatic_dispatch=False, execution_allowed=False,
             acceptance_allowed=False, delivery_allowed=False, production_ready=False,
             independent_business_verified=False, closed=False)

# Fixed role and navigation vocabulary, not model-generated instructions.
STEPS = {
    'create_requirement': ('requirements','访谈','填写软件需求'),
    'complete_requirement': ('requirements','访谈','补齐需求后重新提交'),
    'approve_requirement': ('owner','访谈','核对并批准最新需求'),
    'revise_requirement': ('requirements','访谈','创建新版需求'),
    'plan_architecture': ('architect','访谈','预览架构请求或人工规划'),
    'review_architecture': ('owner','访谈','恢复并审核架构草案'),
    'generate_module': ('developer','访谈','按依赖顺序预览下一批模型请求'),
    'assemble_candidate': ('owner','访谈','合并批次并审批保存候选'),
    'recover_draft': ('owner','访谈','复核未保存的单次草案；丢失时须重新授权生成'),
    'model_unavailable': ('owner','模型配置中心','检查本地模型配置和额度；可人工规划'),
    'model_unresolved': ('owner','访谈','模型调用尚未确认结束，不要重复调用'),
    'handoff': ('reviewer','访谈','检查跨模块关系并审批移交'),
    'register_issues': ('owner','导入项目检查','登记只读整改问题台账'),
    'review_issues': ('reviewer','导入项目检查','人工复核待处理问题'),
    'register_tasks': ('owner','导入项目检查','为已确认问题登记任务'),
    'paused': ('owner','整改工作区','检查暂停原因，按原流程恢复'),
    'unresolved_execution': ('owner','访谈','存在未确认执行或历史异常，禁止重试'),
    'ambiguous_candidate': ('owner','整改工作区','明确当前候选版本，勿覆盖历史'),
    'freeze_acceptance': ('tester','整改工作区','冻结独立验收条件'),
    'repair_candidate': ('developer','整改工作区','预览修复草案并人工审批'),
    'record_static': ('tester','整改工作区','计算并登记当前静态验收证据'),
    'static_failed': ('developer','整改工作区','检查静态失败并继续整改'),
    'merge_repair': ('owner','访谈','预览并审批累计合并'),
    'stale_sources': ('owner','整改工作区','复核过期或失效的累计来源'),
    'preview_test': ('tester','访谈','检查本机镜像并预览累计测试授权'),
    'approve_test': ('owner','访谈','复核并批准现有一次性测试授权'),
    'run_local_test': ('tester','访谈','查看已批准的本机测试命令；先停服务'),
    'review_test_grants': ('owner','访谈','存在多份当前授权，人工确认并撤销不用的授权'),
    'diagnose_failure': ('reviewer','整改工作区','核对失败证据，人工选择已有整改任务与当前累计源码，预览受控模型修复'),
    'inspect_test_environment': ('tester','访谈','检查测试环境、退出状态和清理情况'),
    'independent_business_required': ('tester','访谈','候选测试零退出；仍须独立业务验收'),
    'test_limit': ('owner','访谈','测试记录达到上限，需人工复核'),
    'import_review': ('reviewer','导入项目检查','使用已有导入整改流程'),
    'inactive': ('owner','访谈','项目未激活，先人工检查'),
    'integrity_blocked': ('owner','访谈','历史或当前数据未通过校验，人工排查'),
}


def finish(data, step, **extra):
    role,page,label=STEPS[step]
    value={**data, **extra, 'next_step':step, 'role':role, 'page':page,
           'instruction':label, **FLAGS}
    return {**value, 'state_fingerprint':nd.digest(value)}


def latest(db,pid):
    return db.scalar(select(Interview).where(Interview.project_id==pid).order_by(Interview.id.desc()).limit(1))


def model_step(db, data, rows, step, **extra):
    if any(r.state=='reserved' for r in rows): return finish(data,'model_unresolved')
    if len(rows)>=20 or sum(r.state!='pending' for r in rows)>=5:
        return finish(data,'model_unavailable',model_blocker='requirement_attempt_limit',**extra)
    try:
        nm.config();nm.shared_budget(db,nm.lm.now())
    except (ValueError, HTTPException):
        return finish(data,'model_unavailable',model_blocker='configuration_budget_or_history',**extra)
    return finish(data,step,**extra)


def derive(db,pid,expected_iid,src):
    project=db.get(Project,pid)
    if not project: raise HTTPException(404,'项目不存在')
    data={'project_id':pid,'interview_id':None,'requirement_state':None}
    if blocked(db,pid):
        link=db.scalar(select(ir.Handoff).where(ir.Handoff.imported_id==pid))
        if link:
            saved=nd.existing(db,link.project_id,link.interview_id)
            if not saved or not ir.existing(db,link.project_id,link.interview_id,saved[0].snapshot,saved[0].requirement_hash): raise ValueError('移交来源异常')
            data.update(source_project_id=link.project_id,source_interview_id=link.interview_id)
        return finish(data,'import_review')
    if project.status!='active': return finish(data,'inactive')
    row=latest(db,pid)
    if (row.id if row else None)!=expected_iid: raise ValueError('需求版本变化')
    if not row: return finish(data,'create_requirement')
    data.update(interview_id=row.id,requirement_state=row.state,requirement_hash=row.fingerprint)
    if hash_body(row.body)!=row.fingerprint: raise ValueError('需求指纹异常')
    missing=report(json.loads(row.body))
    if row.state=='draft': return finish(data,'complete_requirement' if missing else 'approve_requirement',missing_count=len(missing))
    if row.state=='rejected': return finish(data,'revise_requirement')
    if row.state!='approved' or missing: raise ValueError('需求状态异常')
    iid=row.id;nd.requirement(db,pid,iid)
    saved=nd.existing(db,pid,iid)
    fr,rows,done,_=mg.checked(db,pid,iid)
    data.update(model_attempts_used=sum(r.state!='pending' for r in rows),
                model_preview_count=len(rows),module_count=len(fr[0]['modules']) if fr else 0,
                modules_complete=len(done),candidate_revision=saved[1]['revision'] if saved else None)
    if any(r.state=='reserved' for r in rows): return finish(data,'model_unresolved')
    if not saved:
        if fr:
            modules=[dict(id=m['id'],state='complete' if m['id'] in done else 'ready' if all(d in done for d in m['depends_on']) else 'waiting') for m in fr[0]['modules']]
            data['modules']=modules
            if all(m['state']=='complete' for m in modules): return finish(data,'assemble_candidate')
            return model_step(db,data,rows,'generate_module',ready_modules=[m['id'] for m in modules if m['state']=='ready'])
        proposals=sorted(r.id for r in rows if r.state=='success' and json.loads(r.plan).get('kind')==mg.ARCH)
        if proposals: return finish(data,'review_architecture',architecture_proposals=proposals)
        if any(r.state=='success' for r in rows): return finish(data,'recover_draft')
        return model_step(db,data,rows,'plan_architecture')
    original,_,req,_=ir.source(db,pid,iid,True)
    h=ir.existing(db,pid,iid,original,req)
    if not h: return finish(data,'handoff')
    target=h['imported_project_id'];data['imported_project_id']=target
    ledger=db.get(ImportIssueLedger,target)
    if not ledger:
        if db.scalar(select(AuditLog.id).where(AuditLog.action=='import.issues_registered',AuditLog.target==str(target)).limit(1)) is not None: raise ValueError('台账历史缺失')
        return finish(data,'register_issues')
    if src is None or inventory(src[1])!=inventory(original): raise ValueError('移交基线异常')
    issues,histories,_=context(db,target,src)
    tasks=[t for t in list_tasks_in_session(db,target,src)['tasks'] if t['current']]
    head,entries,previous,_,_=rm.history(db,pid,iid,original,src[1],h)
    data.update(head=sha(head),revision_count=len(entries),issue_count=len(issues))
    decisions={i:histories[i][-1]['payload']['review']['decision'] if histories[i] else 'needs_review' for i in issues}
    data['pending_review_count']=sum(v=='needs_review' for v in decisions.values())
    task_ids={t['plan']['issue']['issue_id'] for t in tasks}
    data['pending_task_count']=sum(v=='confirmed' and i not in task_ids for i,v in decisions.items())
    # Validate full test histories, including deleted audit records, before guidance.
    records=[(r,ev) for r,ev in ct.all_rows(db) if r.project_id==pid and r.interview_id==iid]
    data['test_count']=len(records)
    try: runner.check_available(db,'')
    except HTTPException as e:
        if e.status_code!=409: raise
        return finish(data,'unresolved_execution')
    if db.scalar(select(nm.lm.ModelAttempt.id).where(nm.lm.ModelAttempt.project_id==target,nm.lm.ModelAttempt.state=='reserved').limit(1)) is not None:
        return finish(data,'model_unresolved')
    work=[]
    try:
        no_unresolved(db,target,'')  # verify all target model audits even if no current tasks
    except HTTPException as e:
        if e.status_code!=409: raise
        return finish(data,'unresolved_execution')
    for t in tasks:
        issue=t['plan']['issue']['issue_id']; binding,baseline=ia.current_task(db,target,issue,src)
        ctrl=state(db,target,issue); snap=ia.current_snapshot(db,target,issue,binding,baseline)
        plan=ia.load_plan(db,target,issue,binding,baseline)
        results=ia.load_results(db,target,issue,binding,baseline,plan,src[1],ctrl['epoch'])
        relevant=[r for r in results if snap and r['revision']==snap.revision and r['epoch']==ctrl['epoch']]
        old=previous.get(issue); merged=bool(old and snap and all(old[0][k]==v for k,v in [('binding',binding),('repair_revision',snap.revision),('control_epoch',ctrl['epoch'])]))
        if ctrl['paused']: step='paused'
        elif snap is None and db.scalar(select(PrimarySnapshot.revision).where(PrimarySnapshot.project_id==target,PrimarySnapshot.task==issue,PrimarySnapshot.binding==binding).limit(1)) is not None: step='ambiguous_candidate'
        elif old and old[0]['binding']!=binding: step='stale_sources'
        elif not plan: step='freeze_acceptance'
        elif not snap: step='repair_candidate'
        elif len(relevant)!=1: step='record_static'
        elif not rm.passed_static(relevant[0]['candidate_results']): step='static_failed'
        elif old and (old[0]['binding']!=binding or (snap.revision==old[0]['repair_revision'] and not merged)): step='stale_sources'
        elif not merged: step='merge_repair'
        else: step='merged'
        work.append(dict(issue=issue,code=t['plan']['issue']['code'],step=step,repair_revision=snap.revision if snap else None))
    data['tasks']=work
    # Pause/ambiguity take precedence over new work; pending tasks/ reviews remain visible.
    for step in ('paused','ambiguous_candidate','stale_sources'):
        if any(t['step']==step for t in work): return finish(data,step,focus_issue=next(t['issue'] for t in work if t['step']==step))
    if set(previous)-task_ids: return finish(data,'stale_sources')
    if data['pending_review_count']: return finish(data,'review_issues')
    if data['pending_task_count']: return finish(data,'register_tasks')
    for step in ('freeze_acceptance','repair_candidate','static_failed','record_static','merge_repair'):
        if any(t['step']==step for t in work): return finish(data,step,focus_issue=next(t['issue'] for t in work if t['step']==step))
    scope,_=ct.current(db,pid,iid,(h,src))
    # Independent CLI observations are reviewed in their dedicated panel, not pytest diagnosis.
    records=[(r,ev) for r,ev in records if 'oracle' not in ev[0]['plan']]
    views=[ct.view(r,ev,ev[0]['plan']['scope']==scope) for r,ev in records]
    data['current_tests']=[dict(id=v['id'],state=v['state'],diagnosis=v['diagnosis']) for v in views if v['current_version_verified']]
    data['stale_test_count']=sum(not v['current_version_verified'] for v in views)
    live=[v for v in views if v['current_version_verified'] and v['state'] in ('preview','approved')]
    if len(live)>1: return finish(data,'review_test_grants')
    if live: return finish(data,'approve_test' if live[0]['state']=='preview' else 'run_local_test',focus_test=live[0]['id'])
    terminal=[(ev[-1]['at'],v) for (r,ev),v in zip(records,views) if v['current_version_verified'] and v['result']]
    if terminal:
        most_recent=max(t for t,_ in terminal); latest_results=[v for t,v in terminal if t==most_recent]
        if len(latest_results)!=1: return finish(data,'inspect_test_environment',test_result_ambiguous=True)
        v=latest_results[0];s=v['state']
        step='independent_business_required' if s=='exit_zero_unverified' else 'diagnose_failure' if s=='test_exit_nonzero' and v['result']['exit_code']==1 else 'inspect_test_environment'
        return finish(data,step,focus_test=v['id'],diagnostic_signals=v['diagnosis']['signals'],root_cause_verified=False)
    return finish(data,'test_limit' if data['test_count']>=ct.MAX_RECORDS else 'preview_test')


@router.get('')
def status(pid:int):
    # Pre-read external ledger helpers, then re-check all identities within one
    # SQLite transaction. No nested session writes or outbound calls.
    try:
        _legacy_guard()
        with SessionLocal() as db:
            if not db.get(Project,pid): raise HTTPException(404,'项目不存在')
            row=latest(db,pid);iid=row.id if row else None
            target=None
            if row and row.state=='approved' and not blocked(db,pid):
                saved=nd.existing(db,pid,iid)
                if saved:
                    h=ir.existing(db,pid,iid,saved[0].snapshot,row.fingerprint)
                    if h and db.get(ImportIssueLedger,h['imported_project_id']): target=h['imported_project_id']
        src=sources(target) if target is not None else None
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            return derive(db,pid,iid,src)
    except HTTPException as e:
        if e.status_code==404:
            with SessionLocal() as db:
                if not db.get(Project,pid): raise
        if e.status_code not in (404,409): raise
        return finish({'project_id':pid},'integrity_blocked')
    except (ValueError,KeyError,TypeError,UnicodeError,RecursionError,zipfile.BadZipFile,OSError):
        return finish({'project_id':pid},'integrity_blocked')


class Prepare(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    state_fingerprint: nd.Hash
    module_id: str|None=Field(default=None,max_length=80)
    architecture_id: nd.Hash|None=None
    image_id: str|None=Field(default=None,pattern=r'^sha256:[0-9a-f]{64}$')


# This lock only serializes the new convenience route in this process; delegated
# R11/R11B/R11D/R11E checks remain authoritative, also for other entry points.
_prepare_lock=threading.Lock()


def recover_preview(pid,iid,kind,mid=None):
    """Rebuild exact current preview messages, without allocating a new attempt."""
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        if kind==mg.ARCH:
            rh,ctx,msg,rows=mg.arch_context(db,pid,iid)
            expected=dict(requirement_hash=rh,context_fingerprint=ctx,messages_sha256=nd.digest(msg),config=mg.arch_config())
        else:
            m,fp,deps,ctx,msg,rows=mg.batch_context(db,pid,iid,mid)
            expected=dict(module_id=mid,module_plan=fp,paths=m['paths'],dependency_revisions=deps,context_fingerprint=ctx,messages_sha256=nd.digest(msg),config=mg.config())
        now=nm.lm.now();nm.shared_budget(db,now)
        matches=[]
        for r in rows:
            if r.state!='pending': continue
            _,p,_=nm.load(db,pid,iid,r.id)
            if p.get('kind')==kind and p['created_at']<=now<p['expires_at'] and all(p.get(k)==v for k,v in expected.items()):
                matches.append((p['created_at'],r.id,r.fingerprint,p))
        if matches:
            _,ident,fp,p=min(matches)
            return dict(id=ident,fingerprint=fp,plan=p,messages=msg,model_called=False),True
    return None,False


@router.post('/prepare')
def prepare(pid:int,body:Prepare):
    """Explicitly prepare a narrow next operation; never confirm it here.

    R12 state hash is a stale-view guard, not an authorization. The delegated
    endpoint revalidates its own inputs; its original approval must still be
    consumed separately. A concurrent change between projection and delegation
    may cause a rejection or an unused preview, never a new execution privilege.
    """
    if not _prepare_lock.acquire(blocking=False): raise HTTPException(409,'已有统一研发预览正在处理')
    try:
        s=status(pid);step=s['next_step'];iid=s.get('interview_id')
        if body.state_fingerprint!=s['state_fingerprint'] or iid is None: raise HTTPException(409,'研发状态已改变，请刷新')
        expected={'generate_module':'module_id','review_architecture':'architecture_id','preview_test':'image_id'}.get(step)
        supplied={k for k in ('module_id','architecture_id','image_id') if getattr(body,k) is not None}
        if supplied-({expected} if expected else set()): raise HTTPException(422,'当前步骤不接受这些参数')
        reused=False;input_body=None
        if step=='plan_architecture':
            preview,reused=recover_preview(pid,iid,mg.ARCH)
            if preview is None: preview=mg.preview_arch(pid,iid)
            action='run_architecture'
        elif step=='generate_module':
            ready=s['ready_modules'];mid=body.module_id or (ready[0] if len(ready)==1 else None)
            if mid not in ready: raise HTTPException(409,'请选择就绪模块')
            preview,reused=recover_preview(pid,iid,mg.KIND,mid)
            if preview is None: preview=mg.preview_batch(pid,iid,mg.BatchRequest(module_id=mid))
            action='run_module'
        elif step=='review_architecture':
            choices=s['architecture_proposals'];ident=body.architecture_id or (choices[0] if len(choices)==1 else None)
            if ident not in choices: raise HTTPException(409,'请选择架构草案')
            input_body=mg.get_arch(pid,iid,ident)['proposal']
            preview=mg.preview_plan(pid,iid,mg.Planning.model_validate(input_body));action='freeze_architecture'
        elif step=='assemble_candidate':
            input_body=mg.assemble(pid,iid)['draft']
            preview=nd.preview(pid,iid,nd.Draft.model_validate(input_body));action='save_candidate'
        elif step=='merge_repair':
            task=next(t for t in s['tasks'] if t['issue']==s['focus_issue'])
            input_body=dict(issue=task['issue'],parent_revision=s['head'],repair_revision=task['repair_revision'])
            preview=rm.preview(pid,iid,rm.Merge.model_validate(input_body));action='confirm_merge'
        elif step=='preview_test':
            if body.image_id is None: raise HTTPException(422,'需要本机可信镜像 ID')
            preview=ct.preview(pid,iid,ct.Preview(revision=s['head'],image_id=body.image_id));action='approve_test'
        elif step=='approve_test':
            matches=[t for t in ct.listing(pid,iid)['tests'] if t['id']==s['focus_test'] and t['state']=='preview' and t['current_version_verified']]
            if len(matches)!=1: raise HTTPException(409,'测试预览已变化')
            preview=matches[0];action='approve_test';reused=True
        else: raise HTTPException(409,'此步骤请进入原工作区人工处理')
        return dict(project_id=pid,interview_id=iid,action=action,preview=preview,input=input_body,reused=reused,**FLAGS)
    except (ValueError,KeyError,TypeError,RecursionError):
        raise HTTPException(409,'预览校验未通过，请刷新并核对原工作区') from None
    finally: _prepare_lock.release()

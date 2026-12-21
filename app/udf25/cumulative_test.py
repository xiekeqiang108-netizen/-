"""R11E: one-shot local test of the full cumulative review ZIP.
Candidate-controlled pytest is not independent business acceptance. No HTTP execution.
"""
import json
import os
import secrets
import tempfile
import zipfile
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.exc import IntegrityError
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources, list_tasks_in_session
from ..project_import import canonical
from . import revision_merge as rm, new_project_draft as nd, integration_review as ir
from . import independent_acceptance as ia, authorization as auth, isolated_runner as runner
from .remediation_control import state
from .snapshot_records import PrimarySnapshot
from .repair_records import ModelAttempt
from .run_diagnostics import checked_signals, classify
from .route_guards import _legacy_guard
from .workspace import inventory, sha, HEX

router = APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/cumulative-tests')
ACTION = 'new_project.cumulative_test_r11e'
MAX_RECORDS = 40
TTL = 900
FLAGS = dict(acceptance_allowed=False, delivery_allowed=False, independent_business_verified=False,
             production_ready=False, closed=False, automatic_repair=False)

class CumulativeTest(Base):
    __tablename__ = 'new_project_test_r11e'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    interview_id: Mapped[int] = mapped_column(ForeignKey('interviews_v33.id'), index=True)
    events: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class Preview(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    revision: nd.Hash
    image_id: str = Field(pattern=r'^sha256:[0-9a-f]{64}$')
    oracle_case: str | None = Field(default=None,pattern=r'^[A-Za-z0-9_-]{1,32}$')

class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    fingerprint: nd.Hash
    confirmed: Literal[True]


def bad(message='累计测试记录、版本或授权校验失败'):
    return HTTPException(409,message)


def read(db,row):
    try:
        ev=json.loads(row.events);p=ev[0]['plan']; kinds=[e['event'] for e in ev]
        from . import business_oracle as bo
        image=Preview(revision=p['revision'],image_id=p['policy']['image_id']).image_id
        oracle=p.get('oracle')
        if oracle is not None and oracle!=bo.binding(db,row.project_id,row.interview_id,p['scope']['requirement_hash'],oracle['case_id']): raise ValueError()
        expected_policy=bo.policy(image,oracle) if oracle is not None else auth.isolation_policy(image)
        evidence_kind=bo.KIND if oracle is not None else 'candidate_controlled_exit_only'
        if (kinds not in (['preview'],['preview','approved'],['preview','approved','revoked'],
                          ['preview','approved','started'],['preview','approved','started','finished'],
                          ['preview','approved','started','stop_requested'],
                          ['preview','approved','started','stop_requested','finished'])
            or canonical(ev)!=row.events or nd.digest(ev)!=row.fingerprint
            or p['protocol']!='r11e-cumulative-test-v1' or p['id']!=row.id
            or p['project_id']!=row.project_id or p['interview_id']!=row.interview_id
            or not HEX.fullmatch(row.id) or not HEX.fullmatch(p['revision'])
            or p['policy']!=expected_policy or p['evidence_kind']!=evidence_kind
            or p['expires_at']!=ev[0]['at']+TTL
            or any(type(e['at']) is not int for e in ev)
            or [e['at'] for e in ev]!=sorted(e['at'] for e in ev)):
            raise ValueError()
        trails=list(db.scalars(select(AuditLog.detail).where(AuditLog.action==ACTION,AuditLog.target==row.id).order_by(AuditLog.id)))
        if trails!=[nd.digest(ev[:i+1]) for i in range(len(ev))]: raise ValueError()
        for e in ev[1:]:
            if e['event'] in ('approved','started') and e['at']>=p['expires_at']: raise ValueError()
        if len(ev)>=3 and ev[2]['event']=='started':
            start=ev[2]['start']
            if start!=make_start(p,start['run_token'],ev[2]['at'],nd.digest(ev[:2])) or len(start['run_token'])!=32 or any(c not in '0123456789abcdef' for c in start['run_token']): raise ValueError()
        stopped='stop_requested' in kinds
        if stopped and ev[3]!={'event':'stop_requested','at':ev[3]['at'],'start_fingerprint':nd.digest(ev[2]['start'])}: raise ValueError()
        if kinds[-1]=='finished':
            result=ev[-1]['result']
            if (result['state'] not in runner.TERMINAL or result['finished_at']!=ev[-1]['at']
                or result['start_fingerprint']!=nd.digest(ev[2]['start'])
                or any(result.get(k)!=v for k,v in FLAGS.items())
                or result['evidence_kind']!=evidence_kind
                or type(result['cleanup_confirmed']) is not bool
                or (result['state']=='cleanup_unconfirmed')==result['cleanup_confirmed']): raise ValueError()
            if result.get('stop_request_fingerprint')!=(nd.digest(ev[:4]) if stopped else None) or (stopped and result['state'] not in ('stale','cleanup_unconfirmed')): raise ValueError()
            checked_signals(result)
            if oracle is not None and result.get('oracle_result')!=bo.compare(oracle,result): raise ValueError()
            if oracle is None and ('oracle_result' in result or 'full_output' in result): raise ValueError()
        return ev
    except (ValueError,KeyError,TypeError,IndexError,AttributeError): raise bad('累计测试历史完整性异常') from None


def all_rows(db):
    rows=db.scalars(select(CumulativeTest)).all()
    audit_ids=set(db.scalars(select(AuditLog.target).where(AuditLog.action==ACTION)))
    if audit_ids!={r.id for r in rows}: raise bad('累计测试历史缺失')
    return [(r,read(db,r)) for r in rows]


def ensure_idle(db):
    for _,ev in all_rows(db):
        if ev[-1]['event'] in ('started','stop_requested') or (ev[-1]['event']=='finished' and ev[-1]['result']['state']=='cleanup_unconfirmed'):
            raise bad('存在未确认结束或清理的累计测试，禁止继续执行或恢复')


def append(db,row,ev,event):
    new=ev+[event];fp=nd.digest(new)
    row.events=canonical(new);row.fingerprint=fp
    db.add(AuditLog(action=ACTION,target=row.id,detail=fp))
    return new


def source_snapshot(pid,iid):
    _legacy_guard()
    with SessionLocal() as db:
        original,_,req,_=ir.source(db,pid,iid,True)
        h=ir.existing(db,pid,iid,original,req)
        if not h: raise bad('请先移交并登记整改台账')
    return h,sources(h['imported_project_id'])


def current(db,pid,iid,source,*,allowed_attempt=None):
    handoff,src=source
    original,plan,req,_=ir.source(db,pid,iid,True)
    h=ir.existing(db,pid,iid,original,req)
    if h!=handoff or inventory(src[1])!=inventory(original): raise bad('移交基线改变')
    target=h['imported_project_id']
    head,entries,previous,_,_=rm.history(db,pid,iid,original,src[1],h)
    tasks=[]
    for t in list_tasks_in_session(db,target,src)['tasks']:
        if not t['current']: continue
        issue=t['plan']['issue']['issue_id'];binding,baseline=ia.current_task(db,target,issue,src)
        ctrl=state(db,target,issue)
        snap=ia.current_snapshot(db,target,issue,binding,baseline)
        if ctrl['paused']: raise bad('存在暂停整改任务，需先人工处理')
        if not snap and db.scalar(select(PrimarySnapshot.revision).where(PrimarySnapshot.project_id==target,
                PrimarySnapshot.task==issue,PrimarySnapshot.binding==binding).limit(1)) is not None:
            raise bad('整改候选存在歧义')
        tasks.append(dict(issue=issue,binding=binding,control_epoch=ctrl['epoch'],repair_revision=snap.revision if snap else None))
    by_issue={t['issue']:t for t in tasks}
    for issue,(entry,_) in previous.items():
        t=by_issue.get(issue)
        if not t or any(t[k]!=entry[k] for k in ('binding','control_epoch','repair_revision')): raise bad('累计版本来源过期，需先重新合并')
    if db.scalar(select(ModelAttempt.id).where(ModelAttempt.project_id==target,ModelAttempt.state=='reserved',ModelAttempt.id!= (allowed_attempt or '')).limit(1)) is not None:
        raise bad('整改模型调用尚未结束')
    scope=dict(requirement_hash=req,handoff=nd.digest(h),imported_project_id=target,revision=sha(head),
               source_history=nd.digest(entries),tasks=tasks,files=inventory(head))
    return scope,head


def plan_matches(db,pid,iid,source,plan):
    scope,raw=current(db,pid,iid,source)
    if scope!=plan['scope'] or plan['revision']!=scope['revision']: raise bad('累计版本或整改来源已改变')
    return raw


def get_row(db,pid,iid,ident):
    row=db.get(CumulativeTest,ident)
    if row is None or row.project_id!=pid or row.interview_id!=iid: raise HTTPException(404,'未找到本项目测试授权')
    return row,read(db,row)


def view(row,ev,current_version=None):
    p=ev[0]['plan'];last=ev[-1];s=last['event'];result=last.get('result')
    if s in ('preview','approved') and auth.now()>=p['expires_at']: s='expired'
    if s=='finished': s=result['state']
    diagnosis=None
    if result:
        labels,_=checked_signals(result);kind,advice=classify(s,result['exit_code'])
        diagnosis=dict(kind=kind,advice=advice,signals=labels,root_cause_verified=False,
                       manual_review_candidate='oracle' not in p and current_version is True and s=='test_exit_nonzero' and result['cleanup_confirmed'])
    return dict(id=row.id,plan=p,fingerprint=row.fingerprint,state=s,result=result,
                current_version_verified=current_version,diagnosis=diagnosis,stop_requested=any(e['event']=='stop_requested' for e in ev),execution_allowed=False,**FLAGS)


def guarded(fn):
    # Only structured, fixed errors leave the API; never include candidate contents or logs.
    from functools import wraps
    @wraps(fn)
    def wrap(*args,**kwargs):
        try: return fn(*args,**kwargs)
        except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile,IntegrityError,RecursionError,OSError):
            raise bad() from None
    return wrap

@router.post('/preview')
@guarded
def preview(pid:int,iid:int,req:Preview):
    source=source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));runner.check_available(db,'')
        rows=all_rows(db)
        if sum(r.project_id==pid and r.interview_id==iid for r,_ in rows)>=MAX_RECORDS: raise bad('累计测试授权记录达到上限')
        scope,_=current(db,pid,iid,source)
        if req.revision!=scope['revision']: raise bad('仅允许当前累计版本')
        ident=secrets.token_hex(32);now=auth.now()
        p=dict(protocol='r11e-cumulative-test-v1',id=ident,project_id=pid,interview_id=iid,revision=req.revision,
               scope=scope,policy=auth.isolation_policy(req.image_id),expires_at=now+TTL,
               evidence_kind='candidate_controlled_exit_only',**FLAGS)
        if req.oracle_case is not None:
            from . import business_oracle as bo
            oracle=bo.binding(db,pid,iid,scope['requirement_hash'],req.oracle_case)
            p.update(oracle=oracle,policy=bo.policy(req.image_id,oracle),evidence_kind=bo.KIND)
        ev=[dict(event='preview',at=now,plan=p)];fp=nd.digest(ev)
        row=CumulativeTest(id=ident,project_id=pid,interview_id=iid,events=canonical(ev),fingerprint=fp)
        db.add(row);db.add(AuditLog(action=ACTION,target=ident,detail=fp));db.commit()
        return view(row,ev,True)

@router.post('/{ident}/approve')
@guarded
def approve(pid:int,iid:int,ident:nd.Hash,req:Decision):
    source=source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));runner.check_available(db,'')
        row,ev=get_row(db,pid,iid,ident);p=ev[0]['plan'];now=auth.now()
        if ev[-1]['event']!='preview' or row.fingerprint!=req.fingerprint or not ev[0]['at']<=now<p['expires_at']: raise bad('测试审批已失效')
        plan_matches(db,pid,iid,source,p)
        ev=append(db,row,ev,dict(event='approved',at=now));db.commit()
        return view(row,ev,True)

@router.post('/{ident}/revoke')
@guarded
def revoke(pid:int,iid:int,ident:nd.Hash,req:Decision):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));row,ev=get_row(db,pid,iid,ident);now=auth.now()
        if ev[-1]['event']!='approved' or row.fingerprint!=req.fingerprint or now<ev[-1]['at']: raise bad('仅允许撤销尚未启动的授权')
        ev=append(db,row,ev,dict(event='revoked',at=now));db.commit()
        return view(row,ev)

@router.get('')
@guarded
def listing(pid:int,iid:int):
    # Historical results remain visible even after source change. Verify ownership independently.
    from ..interview import Interview
    with SessionLocal() as db:
        row=db.get(Interview,iid)
        if row is None or row.project_id!=pid: raise HTTPException(404,'需求不存在')
    try: source=source_snapshot(pid,iid)
    except Exception: source=None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        scope=None
        if source:
            try: scope,_=current(db,pid,iid,source)
            except Exception: pass
        records=[view(r,ev,scope==ev[0]['plan']['scope']) for r,ev in all_rows(db) if r.project_id==pid and r.interview_id==iid]
        return dict(tests=records,execution_allowed=False,**FLAGS)


def make_start(p,token,now,approval):
    return dict(protocol='r11e-local-run-v1',id=p['id'],project_id=p['project_id'],interview_id=p['interview_id'],
                revision=p['revision'],policy=p['policy'],run_token=token,started_at=now,approval=approval)


def check_approved(db,pid,iid,ident,fp,source):
    row,ev=get_row(db,pid,iid,ident);p=ev[0]['plan'];now=auth.now()
    if ev[-1]['event']!='approved' or row.fingerprint!=fp or not ev[-1]['at']<=now<p['expires_at']:
        raise bad('授权已消费、撤销或过期')
    raw=plan_matches(db,pid,iid,source,p);runner.check_available(db,'')
    return row,ev,raw


def reserve(pid,iid,ident,fp):
    source=source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));row,ev,raw=check_approved(db,pid,iid,ident,fp,source)
        now=auth.now()
        if not ev[-1]['at']<=now<ev[0]['plan']['expires_at']: raise bad('授权过期')
        start=make_start(ev[0]['plan'],secrets.token_hex(16),now,fp)
        append(db,row,ev,dict(event='started',at=now,start=start));db.commit()
        return start,raw


def fresh(start):
    pid,iid,ident=start['project_id'],start['interview_id'],start['id'];source=source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));_,ev=get_row(db,pid,iid,ident)
        if ev[-1]['event']!='started' or ev[-1]['start']!=start or not start['started_at']<=auth.now()<ev[0]['plan']['expires_at']: raise bad('执行状态或授权已失效')
        plan_matches(db,pid,iid,source,ev[0]['plan'])


def finish(start,result):
    pid,iid,ident=start['project_id'],start['interview_id'],start['id']
    try: source=source_snapshot(pid,iid)
    except Exception: source=None
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));row,ev=get_row(db,pid,iid,ident)
        if ev[-1]['event'] not in ('started','stop_requested') or ev[2]['start']!=start: raise bad('执行记录失效')
        now=auth.now()
        if now<start['started_at']: raise bad('时钟回拨，保持未知执行阻塞')
        try:
            if source is None or now>=ev[0]['plan']['expires_at']: raise ValueError()
            plan_matches(db,pid,iid,source,ev[0]['plan'])
        except Exception:
            if result['state']!='cleanup_unconfirmed': result=dict(result,state='stale')
        if ev[-1]['event']=='stop_requested':
            result=dict(result,stop_request_fingerprint=row.fingerprint)
            if result['state']!='cleanup_unconfirmed': result['state']='stale'
        result=dict(result,finished_at=now,start_fingerprint=nd.digest(start),evidence_kind='candidate_controlled_exit_only',**FLAGS)
        if 'oracle' in ev[0]['plan']:
            from . import business_oracle as bo
            result.update(evidence_kind=bo.KIND,oracle_result=bo.compare(ev[0]['plan']['oracle'],result))
        append(db,row,ev,dict(event='finished',at=now,result=result));db.commit();return result


def run(pid,iid,ident,fp):
    if os.getenv('UDF_ENABLE_R11E_LOCAL_RUNNER')!='1': raise ValueError('R11E local runner disabled')
    if not all(isinstance(v,str) and HEX.fullmatch(v) for v in (ident,fp)): raise ValueError('invalid identity')
    source=source_snapshot(pid,iid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));_,ev,_=check_approved(db,pid,iid,ident,fp,source)
    with tempfile.TemporaryDirectory(prefix='udf-r11e-') as tmp:
        directory=Path(tmp);docker=runner.LocalDocker(directory);docker.preflight(ev[0]['plan']['policy'])
        start,raw=reserve(pid,iid,ident,fp)
        if 'oracle' in ev[0]['plan']:
            return finish(start,runner.execute_snapshot(docker,directory,start,raw,fresh,observe_full_output=True))
        return finish(start,runner.execute_snapshot(docker,directory,start,raw,fresh))



def stop_plan(db,pid,iid,ident):
    row,ev=get_row(db,pid,iid,ident)
    if ev[-1]['event']!='started': raise bad('仅未结束且未请求停止的执行允许此操作')
    p=dict(protocol='r11e-stop-preview-v1',project_id=pid,interview_id=iid,id=ident,start_fingerprint=nd.digest(ev[2]['start']),event_fingerprint=row.fingerprint)
    return row,ev,dict(p,approval=nd.digest(p),cleanup_proven=False,unlocked=False,**FLAGS)


def stop(pid,iid,ident,approval=None):
    """Local operator only. Durable marker before the targeted signal. No auto unlock."""
    if os.getenv('UDF_ENABLE_R11E_LOCAL_STOP')!='1': raise ValueError('R11E local stop disabled')
    if not HEX.fullmatch(ident): raise ValueError('invalid identity')
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'));row,ev,plan=stop_plan(db,pid,iid,ident)
        if approval is None: return plan
        now=auth.now()
        if approval!=plan['approval'] or now<ev[-1]['at']: raise bad('停止审批失效')
        start=ev[2]['start']
        append(db,row,ev,dict(event='stop_requested',at=now,start_fingerprint=plan['start_fingerprint']));fp=row.fingerprint;db.commit()
    signal='signal_unconfirmed'
    try:
        from .run_stop import signal_container
        with tempfile.TemporaryDirectory(prefix='udf-r11e-stop-') as tmp:
            signal=signal_container(runner.LocalDocker(Path(tmp)),start)
    except Exception:
        pass
    return dict(id=ident,stop_request_fingerprint=fp,signal_status=signal,cleanup_proven=False,unlocked=False,**FLAGS)

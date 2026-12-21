"""R08C project-private reviewed observations, not verified fixes or acceptance."""
import json
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..knowledge_records import Knowledge
from ..models import AuditLog
from ..import_tasks import sources
from ..project_import import canonical
from . import authorization as auth
from .failure_repair import evidence
from .run_diagnostics import bound_record, checked_signals, classify
from .remediation_control import state
from .iteration_history import history_for
from .route_guards import _legacy_guard, _map_error

router = APIRouter(prefix='/api/project-inspection/projects')
PATH = '/{pid}/remediation-tasks/{issue}/learning'
PREFIX = 'remediation-observation-r08c:'
APPROVED = 'import.remediation_observation_approved_r08c'
WITHDRAWN = 'import.remediation_observation_withdrawn_r08c'
LIMIT = 100

class Observation(Base):
    __tablename__ = 'remediation_observations_r08c'
    intent_id: Mapped[str] = mapped_column(String(64),primary_key=True)
    knowledge_id: Mapped[int] = mapped_column(ForeignKey('knowledge_v26.id'),unique=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class Preview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    grant: str = Field(pattern=r'^[0-9a-f]{64}$')
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')
    diagnosis: str = Field(pattern=r'^[0-9a-f]{64}$')

class Approve(Preview):
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool = Field(strict=True)

class Withdraw(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool = Field(strict=True)


def wording(p):
    labels = ', '.join(p['signals']) or 'none'
    return ('Remediation failure observation: '+p['category'],
            'Human-reviewed, candidate-controlled observation; not a verified root cause or successful fix. '
            'Inspect the original test assertions and selected source; reproduce independently before applying advice. '
            'Reported category: '+p['category']+'; fixed signal labels: '+labels+'. '
            'Do not infer a shared root cause from matching labels. Project-private only.')


def audit_values(db,kid,action):
    return db.scalars(select(AuditLog.detail).where(AuditLog.action==action,AuditLog.target==str(kid)).order_by(AuditLog.id)).all()


def read(db,row,k):
    """Validate persisted provenance and exact generated text, including withdrawal."""
    p=json.loads(row.payload)
    if (canonical(p)!=row.payload or auth.digest(p)!=row.fingerprint or
        p['intent_id']!=row.intent_id or k.id!=row.knowledge_id or k.project_id!=p['project_id'] or
        k.previous_id is not None or k.kind!='error' or k.source!=PREFIX+row.intent_id or
        (k.title,k.body)!=wording(p) or audit_values(db,k.id,APPROVED)!=[row.intent_id+':'+row.fingerprint] or
        audit_values(db,k.id,WITHDRAWN)!=([row.fingerprint] if k.status=='withdrawn' else []) or
        k.status not in ('approved','withdrawn')):
        raise ValueError('observation provenance mismatch')
    return p


def valid_source(db,k):
    """Return True for ordinary entries or a still-valid R08C observation.
    Existing knowledge lineage/retrieval remains the common gate.
    Historical observations survive a normal candidate advance, not revoked evidence.
    """
    row=db.scalar(select(Observation).where(Observation.knowledge_id==k.id))
    if row is None:
        return not k.source.startswith(PREFIX) and not audit_values(db,k.id,APPROVED)
    try:
        p=read(db,row,k)
        if k.status!='approved': return False
        pid,issue,grant=p['project_id'],p['issue_id'],p['intent_id']
        _legacy_guard(); src=sources(pid)
        record,intent,plan=bound_record(db,pid,issue,grant)
        result=record['result'] or {}
        tags,retention=checked_signals(result)
        binding,baseline=auth.current(db,pid,issue,src,p['revision'])
        history_for(db,pid,issue,binding,baseline)
        control=state(db,pid,issue)
        return (intent.state=='approved' and record['state']=='test_exit_nonzero' and result.get('exit_code')==1 and
                result.get('cleanup_confirmed') is True and retention=='candidate_controlled_tail_labels_only' and
                record['result_fingerprint']==p['result_fingerprint'] and record['start']['revision']==p['revision'] and
                (binding,baseline)==(plan['binding'],plan['baseline']) and not control['paused'] and
                control['epoch']==plan.get('control_epoch',0) and tags==p['signals'] and
                classify(record['state'],result['exit_code'])[0]==p['category'])
    except (HTTPException,ValueError,TypeError,KeyError,AttributeError):
        return False


def plan(db,pid,issue,src,request):
    ev=evidence(db,pid,issue,src,request.revision,request.grant,request.diagnosis)
    if (db.get(Observation,request.grant) is not None or
        db.scalar(select(AuditLog.id).where(AuditLog.action==APPROVED,
            AuditLog.detail.startswith(request.grant+':',autoescape=True)).limit(1)) is not None or
        db.scalar(select(Knowledge.id).where(Knowledge.source==PREFIX+request.grant).limit(1)) is not None):
        raise HTTPException(409,'此失败证据已登记经验（含撤回历史）')
    # Bounded review queue; matching labels are NOT semantic equivalence.
    rows=db.execute(select(Observation,Knowledge).join(Knowledge,Knowledge.id==Observation.knowledge_id)
                    .where(Knowledge.project_id==pid).limit(LIMIT+1)).all()
    if len(rows)>=LIMIT: raise HTTPException(409,'项目整改经验已达初始上限')
    p=dict(protocol='r08c-observation-v1',project_id=pid,issue_id=issue,intent_id=request.grant,
           revision=request.revision,diagnosis=request.diagnosis,result_fingerprint=ev['result_fingerprint'],
           category=ev['category'],signals=ev['diagnostic_signals'],root_cause_verified=False,
           successful_fix_verified=False,global_scope=False,acceptance_allowed=False)
    similar=[]
    for row,k in rows:
        old=read(db,row,k)
        if (old['category'],old['signals'])==(p['category'],p['signals']): similar.append(k.id)
    title,body=wording(p)
    return dict(plan=p,title=title,body=body,similar_signal_ids=sorted(similar),
                fingerprint=auth.digest([p,sorted(similar)]),model_called=False)


@router.post(PATH+'/preview')
def preview(pid:int,issue:str,request:Preview):
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            return plan(db,pid,issue,src,request)
    except Exception as exc: _map_error(exc)


@router.post(PATH)
def approve(pid:int,issue:str,request:Approve):
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            view=plan(db,pid,issue,src,request)
            if request.confirmed is not True or request.fingerprint!=view['fingerprint']:
                raise HTTPException(409,'经验审批失效')
            p=view['plan'];fp=auth.digest(p)
            k=Knowledge(project_id=pid,kind='error',title=view['title'],body=view['body'],source=PREFIX+request.grant,status='approved')
            db.add(k);db.flush()
            db.add(Observation(intent_id=request.grant,knowledge_id=k.id,payload=canonical(p),fingerprint=fp))
            db.add(AuditLog(action=APPROVED,target=str(k.id),detail=request.grant+':'+fp))
            db.commit()
            return dict(knowledge_id=k.id,**view)
    except Exception as exc: _map_error(exc)


@router.get(PATH)
def listing(pid:int,issue:str):
    from ..knowledge_records import project
    try:
        with SessionLocal() as db:
            project(db,pid)
            rows=db.execute(select(Observation,Knowledge).join(Knowledge,Knowledge.id==Observation.knowledge_id)
                            .where(Knowledge.project_id==pid).limit(LIMIT+1)).all()
            out=[]
            for row,k in rows:
                p=read(db,row,k)
                if p['issue_id']==issue:
                    out.append(dict(knowledge_id=k.id,intent_id=row.intent_id,plan=p,status=k.status,
                                    valid_for_retrieval=valid_source(db,k),fingerprint=row.fingerprint))
            return dict(observations=out,global_scope=False,acceptance_allowed=False)
    except Exception as exc: _map_error(exc)


@router.post(PATH+'/{grant}/withdraw')
def withdraw(pid:int,issue:str,grant:str,request:Withdraw):
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            row=db.get(Observation,grant)
            k=db.get(Knowledge,row.knowledge_id) if row else None
            if k is None or k.project_id!=pid: raise HTTPException(404,'经验不存在')
            p=read(db,row,k)
            if p['issue_id']!=issue: raise HTTPException(404,'经验不存在')
            if k.status!='approved' or request.confirmed is not True or request.fingerprint!=row.fingerprint:
                raise HTTPException(409,'撤回审批无效')
            k.status='withdrawn';db.add(AuditLog(action=WITHDRAWN,target=str(k.id),detail=row.fingerprint));db.commit()
            return dict(knowledge_id=k.id,status='withdrawn')
    except Exception as exc: _map_error(exc)


def select_observations(db,pid,ids):
    """Explicit selection; bounded deterministic metadata only, never raw log or arbitrary knowledge text."""
    if len(ids)>3 or len(ids)!=len(set(ids)) or any(type(i) is not int or i<=0 for i in ids):
        raise HTTPException(422,'最多选择3条不同的研发观察')
    refs=[]; observations=[]
    for kid in sorted(ids):
        k=db.get(Knowledge,kid)
        if k is None or k.project_id!=pid or k.status!='approved':
            raise HTTPException(409,'研发观察不存在、已撤回或不属于本项目')
        row=db.scalar(select(Observation).where(Observation.knowledge_id==kid))
        if row is None or not valid_source(db,k):
            raise HTTPException(409,'研发观察来源失效或不是R08C观察')
        p=read(db,row,k)
        ref=dict(knowledge_id=kid,fingerprint=row.fingerprint)
        refs.append(ref)
        observations.append(dict(**ref,category=p['category'],signals=p['signals'],
                                 root_cause_verified=False,successful_fix_verified=False))
    return refs,observations


def check_references(db,pid,refs):
    if not isinstance(refs,list) or any(not isinstance(r,dict) or set(r)!={'knowledge_id','fingerprint'} for r in refs):
        raise HTTPException(409,'研发观察引用格式异常')
    actual,observations=select_observations(db,pid,[r['knowledge_id'] for r in refs])
    if actual!=refs: raise HTTPException(409,'研发观察引用已变化')
    return observations

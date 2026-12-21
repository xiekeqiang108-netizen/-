"""R04 owner-confirmed test intent. No executable runner."""
import json
import secrets
import time
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, Integer, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.exc import OperationalError
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..import_tasks import sources, list_tasks_in_session
from ..project_import import canonical
from .snapshot_records import PrimarySnapshot, BoundReview, validate
from .workspace import sha
from .remediation_control import active_epoch, state as control_state
from .route_guards import _legacy_guard, _map_error

router = APIRouter(prefix='/api/project-inspection/projects')
PURPOSE = 'isolated_pytest_only'
MAX_RECORDS = 100

class TestIntent(Base):
    __tablename__ = 'candidate_test_intents_r04'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    task: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    state_at: Mapped[int] = mapped_column(Integer)

class TestClaim(Base):
    __tablename__ = 'candidate_test_claims_r05'
    intent_id: Mapped[str] = mapped_column(ForeignKey('candidate_test_intents_r04.id'), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))

class ClaimPreview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    image_id: str = Field(pattern=r'^sha256:[0-9a-f]{64}$')

class ClaimDecision(ClaimPreview):
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool = Field(strict=True)


def isolation_policy(image_id):
    return dict(image_id=image_id, argv=['python','-B','-m','pytest','-q','-p','no:cacheprovider'],
                network='none', rootfs_read_only=True, candidate_read_only=True,
                uid=65534, gid=65534, cap_drop=['ALL'], no_new_privileges=True,
                cpu=1, memory_mib=512, pids=64, timeout_seconds=60,
                tmpfs_mib=64, host_secrets=False, docker_socket=False)


def claim_plan(row, p, image_id):
    return dict(protocol='r05-reservation-v1', intent_id=row.id, intent_fingerprint=row.fingerprint,
                project_id=row.project_id, issue_id=row.task, binding=p['binding'], baseline=p['baseline'],
                revision=p['revision'], expires_at=p['expires_at'],
                policy=isolation_policy(image_id), execution_allowed=False, runner_connected=False)


def claim_record(db,row,p):
    receipt=db.get(TestClaim,row.id)
    actions=db.scalars(select(AuditLog.detail).where(AuditLog.target==str(row.project_id),
        AuditLog.action=='import.test_intent_claimed_r05',
        AuditLog.detail.startswith(row.fingerprint+':'))).all()
    if receipt is None and not actions: return None
    try:
        data=json.loads(receipt.payload)
        image_id=ClaimPreview(image_id=data['plan']['policy']['image_id']).image_id
        if (set(data)!= {'plan','claimed_at'} or canonical(data)!=receipt.payload or
            digest(data)!=receipt.fingerprint or data['plan']!=claim_plan(row,p,image_id) or
            type(data['claimed_at']) is not int or not p['created_at']<=data['claimed_at']<p['expires_at'] or
            row.state not in ('approved','revoked') or actions!=[row.fingerprint+':'+receipt.fingerprint] or
            (row.state=='approved' and data['claimed_at']<row.state_at) or
            (row.state=='revoked' and data['claimed_at']>row.state_at)):
            raise ValueError('claim integrity mismatch')
        return dict(**data,fingerprint=receipt.fingerprint)
    except (AttributeError,ValueError,TypeError,KeyError):
        raise HTTPException(409,'领取记录完整性异常') from None

class Preview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')
    ttl_seconds: int = Field(default=900, ge=300, le=3600, strict=True)

class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool = Field(strict=True)


def now(): return int(time.time())
def digest(p): return sha(canonical(p).encode())

def current(db,pid,issue,src,revision):
    rows = list_tasks_in_session(db,pid,src)['tasks']
    binding, baseline = BoundReview(pid,rows,src[1]).binding(str(pid),issue,'owner')
    validate(db.get(PrimarySnapshot,(pid,issue,binding,revision)),baseline)
    return binding,baseline

def load(db,row):
    try:
        p=json.loads(row.payload)
        if (canonical(p)!=row.payload or digest(p)!=row.fingerprint or p['id']!=row.id or
            p['project_id']!=row.project_id or p['issue_id']!=row.task or p['purpose']!=PURPOSE or
            p['actor']!='owner' or p['execution_allowed'] is not False or
            row.state not in ('pending','approved','revoked') or row.state_at<p['created_at'] or
            p['expires_at']!=p['created_at']+p['ttl_seconds'] or not 300<=p['ttl_seconds']<=3600):
            raise ValueError('invalid approval record')
        history=db.scalars(select(AuditLog.action).where(AuditLog.target==str(row.project_id),AuditLog.detail==row.fingerprint,AuditLog.action.in_(['import.test_intent_approved_r04','import.test_intent_revoked_r04'])).order_by(AuditLog.id)).all()
        valid={'pending':[[]], 'approved':[['import.test_intent_approved_r04']], 'revoked':[['import.test_intent_revoked_r04'],['import.test_intent_approved_r04','import.test_intent_revoked_r04']]}
        if list(history) not in valid[row.state]: raise ValueError('approval audit mismatch')
        return p
    except (ValueError,TypeError,KeyError):
        raise HTTPException(409,'授权记录完整性异常') from None

def status(db,row,p,src):
    claimed=claim_record(db,row,p)
    if row.state=='revoked': return 'revoked'
    control=control_state(db,row.project_id,row.task)
    if control['paused'] or p.get('control_epoch',0)!=control['epoch']: return 'stale'
    t=now()
    if t<row.state_at or t>=p['expires_at'] or (row.state=='pending' and t-p['created_at']>=300): return 'expired'
    try:
        if current(db,row.project_id,row.task,src,p['revision'])!=(p['binding'],p['baseline']): return 'stale'
    except (ValueError,HTTPException): return 'stale'
    if claimed is not None: return 'claimed_not_started'
    return 'pending_confirmation' if row.state=='pending' else 'approved_pending_runner'

def view(row,p,state):
    return dict(id=row.id,plan=p,fingerprint=row.fingerprint,state=state,state_at=row.state_at,
                execution_allowed=False,runner_connected=False)

def operation(pid,issue,kind,body=None,grant_id=None):
    if kind!='revoke': _legacy_guard()
    src=None if kind=='revoke' else sources(pid)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        if kind in ('preview','list','approve'):
            rows=db.scalars(select(TestIntent).where(TestIntent.project_id==pid,TestIntent.task==issue).order_by(TestIntent.id)).all()
        if kind=='preview':
            epoch=active_epoch(db,pid,issue)
            binding,baseline=current(db,pid,issue,src,body.revision)
            if len(rows)>=MAX_RECORDS: raise HTTPException(409,'授权记录达到上限，需人工维护')
            t=now(); ident=secrets.token_hex(32)
            p=dict(id=ident,project_id=pid,issue_id=issue,binding=binding,baseline=baseline,
                   revision=body.revision,purpose=PURPOSE,actor='owner',created_at=t,
                   ttl_seconds=body.ttl_seconds,expires_at=t+body.ttl_seconds,execution_allowed=False)
            if epoch: p['control_epoch']=epoch
            row=TestIntent(id=ident,project_id=pid,task=issue,payload=canonical(p),fingerprint=digest(p),state='pending',state_at=t)
            db.add(row); out=view(row,p,'pending_confirmation'); db.commit(); return out
        if kind=='list':
            return dict(intents=[dict(view(r,p,status(db,r,p,src)),claim=claim_record(db,r,p)) for r in rows for p in [load(db,r)]],execution_allowed=False)
        row=db.get(TestIntent,grant_id)
        if row is None or row.project_id!=pid or row.task!=issue: raise HTTPException(404,'未找到授权')
        p=load(db,row)
        if kind in ('claim_preview','claim'):
            if status(db,row,p,src)!='approved_pending_runner': raise HTTPException(409,'授权未批准、已领取、失效或过期')
            plan=claim_plan(row,p,body.image_id); fingerprint=digest(plan)
            if kind=='claim_preview': return dict(plan=plan,fingerprint=fingerprint,execution_allowed=False)
            if body.confirmed is not True or body.fingerprint!=fingerprint: raise HTTPException(409,'领取确认或指纹无效')
            t=now()
            if t<row.state_at or t>=p['expires_at']: raise HTTPException(409,'授权时钟异常或已过期')
            data=dict(plan=plan,claimed_at=t); receipt=digest(data)
            db.add(TestClaim(intent_id=row.id,payload=canonical(data),fingerprint=receipt))
            db.add(AuditLog(action='import.test_intent_claimed_r05',target=str(pid),detail=row.fingerprint+':'+receipt))
            db.commit()
            return dict(**data,fingerprint=receipt,state='claimed_not_started',execution_allowed=False,runner_connected=False)
        claim_record(db,row,p)
        if body.confirmed is not True or body.fingerprint!=row.fingerprint: raise HTTPException(409,'确认或指纹无效')
        if kind=='approve':
            if status(db,row,p,src)!='pending_confirmation': raise HTTPException(409,'授权已使用、失效或过期')
            if any(status(db,r,load(db,r),src) in ('approved_pending_runner','claimed_not_started') for r in rows if r.id!=row.id):
                raise HTTPException(409,'请先撤销此任务已有有效授权')
            state='approved'; label='approved_pending_runner'
        elif kind=='revoke':
            if row.state=='revoked' or now()<row.state_at: raise HTTPException(409,'已撤销或系统时钟异常')
            state=label='revoked'
        else: raise ValueError('unknown operation')
        row.state=state; row.state_at=now()
        db.add(AuditLog(action='import.test_intent_'+state+'_r04',target=str(pid),detail=row.fingerprint))
        out=view(row,p,label); db.commit(); return out

def call(*args,**kwargs):
    try: return operation(*args,**kwargs)
    except OperationalError as exc:
        if any(k in str(exc.orig).lower() for k in ('locked','busy')): raise HTTPException(409,'数据库正忙，请重试') from None
        raise
    except Exception as exc: _map_error(exc)

PATH='/{pid}/remediation-tasks/{issue}/workspace-authorization'
@router.post(PATH+'/preview')
def preview(pid:int,issue:str,body:Preview): return call(pid,issue,'preview',body)
@router.get(PATH)
def listing(pid:int,issue:str): return call(pid,issue,'list')
@router.post(PATH+'/{grant_id}/approve')
def approve(pid:int,issue:str,grant_id:str,body:Decision): return call(pid,issue,'approve',body,grant_id)
@router.post(PATH+'/{grant_id}/revoke')
def revoke(pid:int,issue:str,grant_id:str,body:Decision): return call(pid,issue,'revoke',body,grant_id)

@router.post(PATH+'/{grant_id}/claim-preview')
def preview_claim(pid:int,issue:str,grant_id:str,body:ClaimPreview): return call(pid,issue,'claim_preview',body,grant_id)
@router.post(PATH+'/{grant_id}/claim')
def claim(pid:int,issue:str,grant_id:str,body:ClaimDecision): return call(pid,issue,'claim',body,grant_id)

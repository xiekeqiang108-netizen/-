"""Single-process model gateway. Cloud access is explicitly enabled at startup."""
import asyncio
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit
import httpx
from sqlalchemy import select, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, Integer
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool
from .audited_write import audited
from .db import Base, SessionLocal
from .models import AIProfile, Project
from .secret_policy import credential, authorize_cloud
from .project_policy import authorize_project
from .budget import reserve
from .outbound_policy import authorize_payload, reject_credentials

router = APIRouter(prefix='/api/v27')
lock = threading.Lock()

from contextvars import ContextVar
from contextlib import contextmanager

_captured=ContextVar('model_usage_trace',default=None)


@contextmanager
def capture_usage(ids):
    token=_captured.set(ids)
    try:
        yield
    finally:
        _captured.reset(token)


class ModelUsage(Base):
    __tablename__ = 'model_usage_v27'
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(String(10))
    profile_id: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cloud: Mapped[int] = mapped_column(Integer)


class Attempt(Base):
    __tablename__ = 'model_attempt_20i'
    usage_id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(32), default='reserved')
    fingerprint: Mapped[str | None] = mapped_column(String(64),index=True)
    reviewed: Mapped[int] = mapped_column(Integer,default=0)
    reserved_micros: Mapped[int] = mapped_column(Integer, default=0)


class LocalUnavailable(RuntimeError):
    """Connection not established. Only explicit local plans may switch."""


UNCERTAIN = ('reserved','transport_unknown','cancelled_unknown','timeout_unknown','invalid_response')


class Review(BaseModel):
    confirmed: StrictBool


@router.post('/projects/{pid}/attempts/{uid}/review')
def review(pid:int,uid:int,body:Review):
    if not body.confirmed or not lock.acquire(blocking=False):
        raise HTTPException(409,'请确认核对结果，并等待当前请求结束')
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            a=db.get(Attempt,uid)
            u=db.get(ModelUsage,uid)
            if not a or not u or not u.cloud or a.project_id!=pid or a.reviewed or a.outcome not in UNCERTAIN:
                raise HTTPException(409,'记录已变更或不属于此项目')
            with audited(db,'model.request_reviewed',pid) as receipt:
                receipt.target=str(uid)
                receipt.detail+=f' outcome={a.outcome}'
                a.reviewed=1
                if u.status=='reserved':
                    u.status='failed'
            return dict(reviewed=True,replayed=False,budget_released=False)
    finally:
        lock.release()


@router.get('/attempts')
def attempts(project_id: int | None = None, pending: bool = False):
    with SessionLocal() as db:
        stmt = select(ModelUsage, Attempt).join(Attempt, Attempt.usage_id == ModelUsage.id)
        if project_id is not None:
            stmt=stmt.where(Attempt.project_id==project_id)
        if pending:
            stmt=stmt.where(ModelUsage.cloud==1,Attempt.reviewed==0,Attempt.outcome.in_(UNCERTAIN))
        rows=db.execute(stmt.order_by(ModelUsage.id.desc()).limit(100))
        return [dict(id=u.id, project_id=a.project_id, profile_id=u.profile_id, day=u.day,
                     cloud=bool(u.cloud), outcome=a.outcome, reviewed=bool(a.reviewed), reserved_micros=a.reserved_micros,
                     prompt_tokens=u.prompt_tokens if u.status=='success' else None,
                     completion_tokens=u.completion_tokens if u.status=='success' else None)
                for u,a in rows]


def local_endpoint(url):
    p = urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError('Invalid model endpoint')
    if (p.username is not None or p.password is not None or not p.netloc
            or any(c.isspace() or ord(c) < 32 or c in '\\?#' for c in url)
            or p.port == 0):
        raise ValueError('Invalid model endpoint')
    local = p.hostname in ('127.0.0.1','::1')
    if not local and p.scheme != 'https':
        raise ValueError('Remote model requires HTTPS')
    return local


def validate_profile(profile):
    import re
    name = profile.api_key_env or ''
    if name and (not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) or name.upper().startswith('UDF_OWNER')):
        raise ValueError('Invalid credential reference')
    for field in ('name', 'provider', 'model', 'base_url', 'api_key_env'):
        reject_credentials(getattr(profile, field, '') or '')
    return local_endpoint(profile.base_url)


def policy():
    return {'cloud_enabled': os.getenv('UDF_ALLOW_CLOUD') == '1',
            'daily_cloud_calls': max(0,int(os.getenv('UDF_DAILY_CLOUD_CALLS','20'))),
            'monthly_cloud_calls': max(0,int(os.getenv('UDF_MONTHLY_CLOUD_CALLS','600'))),
            'max_output_tokens': 2048, 'max_input_chars': 24000, 'concurrency': 1}

@router.get('/policy')
def get_policy():
    return policy()

@router.get('/usage')
def usage():
    with SessionLocal() as db:
        rows = db.scalars(select(ModelUsage).order_by(ModelUsage.id.desc()).limit(100)).all()
        return [{c.name:getattr(r,c.name) for c in r.__table__.columns} for r in rows]

@router.get('/recommend')
def recommend():
    with SessionLocal() as db:
        candidates = []
        for p in db.scalars(select(AIProfile).order_by(AIProfile.id)):
            try: local = validate_profile(p)
            except ValueError: continue
            if local or policy()['cloud_enabled']:
                candidates.append({'profile_id':p.id,'model':p.model,'local':local})
        return sorted(candidates,key=lambda p:not p['local'])

def call_balances(db, day, cfg):
    result = {}
    for period, condition in [('daily', ModelUsage.day == day),
                              ('monthly', ModelUsage.day.like(day[:7] + '-%'))]:
        used = db.scalar(select(func.count(ModelUsage.id)).where(condition, ModelUsage.cloud == 1))
        limit = cfg[period + '_cloud_calls']
        result[period] = dict(limit=limit, used=used, remaining=max(0, limit-used))
    return result


def admit_cloud(db, profile, project_id, messages, output):
    """Use a fresh session. The database lock ends before HTTP starts."""
    from .import_issues import blocked
    from .code_context import SourceGrant
    db.execute(text('BEGIN IMMEDIATE'))
    day = datetime.now(timezone.utc).date().isoformat()
    cfg = policy()
    if not cfg['cloud_enabled'] or validate_profile(profile):
        raise ValueError('Cloud disabled or invalid endpoint')
    for period, counts in call_balances(db, day, cfg).items():
        if not counts['remaining']:
            raise ValueError(period.title() + ' cloud call limit reached')
    if type(project_id) is not int or not db.get(Project, project_id) or blocked(db, project_id) or db.get(SourceGrant, project_id):
        raise RuntimeError('Cloud project policy denied')
    # Compare the same project and message across cloud profiles, even after restart.
    fingerprint=hashlib.sha256(json.dumps([project_id,messages],sort_keys=True,
                                separators=(',',':')).encode()).hexdigest()
    if db.scalar(select(Attempt.usage_id).where(Attempt.fingerprint==fingerprint,
                Attempt.project_id==project_id, Attempt.reviewed==0, Attempt.outcome.in_(UNCERTAIN))):
        raise RuntimeError('Unresolved cloud request; owner review required')
    try:
        authorize_cloud(profile)
        authorize_project(profile, project_id, False)
        authorize_payload(messages)
        key = credential(profile)
        if not key:
            raise ValueError('Missing cloud credential')
        cost = reserve(db, profile, project_id, day, messages, output)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        raise RuntimeError('Cloud authorization or budget denied') from None
    row = ModelUsage(day=day, profile_id=profile.id, status='reserved', cloud=1)
    db.add(row)
    db.flush()
    rid = row.id
    db.add(Attempt(usage_id=rid, project_id=project_id, fingerprint=fingerprint, reserved_micros=cost))
    db.commit()
    return rid, key


def parse_usage(usage):
    """Only record internally consistent, representable token counts."""
    unknown = ('usage_unknown', 0, 0)
    if not isinstance(usage, dict):
        return unknown
    prompt = usage.get('prompt_tokens')
    completion = usage.get('completion_tokens')
    if any(type(n) is not int or n < 0 for n in (prompt, completion)):
        return unknown
    expected = prompt + completion
    total = usage.get('total_tokens', expected)
    if type(total) is not int or total != expected or expected >= 2**63:
        return unknown
    return 'success', prompt, completion


def finish_attempt(rid, status, pt, ct, outcome):
    with SessionLocal() as db:
        row=db.get(ModelUsage,rid)
        row.status=status
        row.prompt_tokens=pt
        row.completion_tokens=ct
        db.get(Attempt,rid).outcome=outcome
        db.commit()


async def complete(profile, messages, max_tokens=2048, project_id=None):
    if project_id is not None:
        from .import_issues import blocked
        with SessionLocal() as db:
            if type(project_id) is not int or project_id <= 0 or not db.get(Project, project_id):
                raise ValueError('Unknown project')
            if blocked(db, project_id):
                raise ValueError("Imported project is inspection-only")
    cfg = policy(); local = validate_profile(profile)
    if not local and project_id is not None:
        from .code_context import SourceGrant
        with SessionLocal() as db:
            if db.get(SourceGrant,project_id): raise ValueError('Source-enabled project requires local models')
    if not local and not cfg['cloud_enabled']: raise ValueError('Cloud disabled by operator policy')
    if not isinstance(messages,(list,tuple)) or any(
            not isinstance(m,dict) or not isinstance(m.get('content'),str) or
            set(m)-{'role','content'} or ('role' in m and m['role'] not in ('user','assistant','system'))
            for m in messages):
        raise ValueError('Unsupported model message')
    messages=[dict(m) for m in messages]
    if sum(len(m['content']) for m in messages) > cfg['max_input_chars']: raise ValueError('Input exceeds character limit')
    if not lock.acquire(blocking=False): raise RuntimeError('Model busy; retry later')
    try:
        if type(max_tokens) is not int or max_tokens < 1:
            raise ValueError('Invalid output limit')
        output = min(max_tokens, cfg['max_output_tokens'])
        with SessionLocal() as db:
            if local:
                row = ModelUsage(day=datetime.now(timezone.utc).date().isoformat(),
                                 profile_id=profile.id, status='reserved', cloud=0)
                db.add(row)
                db.flush()
                rid = row.id
                db.add(Attempt(usage_id=rid, project_id=project_id))
                db.commit()
            else:
                rid, key = admit_cloud(db, profile, project_id, messages, output)
        if _captured.get() is not None:
            _captured.get().append(rid)
        status='failed'; pt=ct=0
        outcome='policy_denied'
        try:
            if local:
                for message in messages:
                    reject_credentials(message['content'])
                key = credential(profile)
                authorize_project(profile, project_id, True)
            outcome='transport_unknown'
            async with httpx.AsyncClient(timeout=90,trust_env=False,follow_redirects=False) as client:
                response = await client.post(profile.base_url.rstrip('/')+'/chat/completions',headers={'Authorization':f'Bearer {key}'} if key else {},json={'model':profile.model,'messages':messages,'max_tokens':min(max_tokens,cfg['max_output_tokens']),'temperature':0.2})
                outcome = 'transport_unknown' if response.status_code >= 500 or response.status_code == 408 else 'http_error'
                response.raise_for_status()
                outcome = 'invalid_response'
                data=response.json()
                content=data['choices'][0]['message']['content']
                if not isinstance(content,str) or not content.strip(): raise ValueError('Invalid model response')
                reject_credentials(content)
                status,pt,ct = parse_usage(data.get('usage'))
                outcome=status
                return content
        except httpx.ConnectError:
            outcome='connect_failed'
            if local:
                raise LocalUnavailable('Local model unavailable') from None
            raise RuntimeError('Model request or credential policy failed') from None
        except (TimeoutError,httpx.TimeoutException):
            outcome='timeout_unknown'
            raise RuntimeError('Model request or credential policy failed') from None
        except asyncio.CancelledError:
            outcome='cancelled_unknown'
            raise
        except Exception:
            raise RuntimeError('Model request or credential policy failed') from None
        finally:
            finish_attempt(rid, status, pt, ct, outcome)
    finally: lock.release()

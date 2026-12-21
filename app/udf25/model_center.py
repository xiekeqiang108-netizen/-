"""R10B: safe model readiness and one-shot, project-bound synthetic cloud probe.
No source, project content, automatic fallback or credentials are returned or sent by the probe.
"""
import asyncio
import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Integer, String, Text, select, text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base, SessionLocal
from ..models import AIProfile, Project, AuditLog
from ..import_issues import blocked
from ..code_context import SourceGrant
from ..model_gateway import validate_profile, policy, complete, call_balances, lock
from ..secret_policy import credential, authorize_cloud
from ..project_policy import authorize_project
from ..budget import check_budget, balances
from ..project_import import canonical
from .local_repair_model import config, strict_json, ModelAttempt

router = APIRouter(prefix='/api/r10b/models')
TTL = 300
PROBE_OUTPUT = 10
PROBE_TEXT = 'Reply with OK.'
TAGS_URL = 'http://127.0.0.1:11434/api/tags'
MAX_TAGS_BYTES = 128 * 1024


class CloudProbe(Base):
    __tablename__ = 'cloud_probe_r10b'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    profile_id: Mapped[int] = mapped_column(Integer)
    plan: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(24))


class Approval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirmed: bool = Field(strict=True)
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')


class LocalCheck(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirmed: bool = Field(strict=True)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def synthetic_messages():
    return [{'role': 'user', 'content': PROBE_TEXT}]


def profile_snapshot(p):
    return {k: getattr(p, k) for k in ('id','base_url','model','api_key_env')}


def gates(db, p, pid):
    """Check existing policy without network or reservation; return only categorical failures."""
    errors = []
    try:
        local = validate_profile(p)
        cfg = policy()
    except (ValueError, TypeError):
        return None, ['invalid_endpoint_or_policy'], None
    if pid is None:
        errors.append('select_project')
    elif blocked(db, pid):
        errors.append('import_inspection_only')
    if not local:
        if not cfg['cloud_enabled']:
            errors.append('cloud_disabled')
        if pid is not None and db.get(SourceGrant, pid):
            errors.append('source_project_local_only')
        try:
            authorize_cloud(p)
        except (ValueError, TypeError):
            errors.append('endpoint_not_authorized')
        try:
            if not credential(p):
                errors.append('credential_missing')
        except (ValueError, TypeError):
            errors.append('credential_binding_invalid')
    else:
        try:
            credential(p)
        except (ValueError, TypeError):
            errors.append('credential_binding_invalid')
    try:
        authorize_project(p, pid, local)
    except (ValueError, TypeError):
        errors.append('project_grant_missing')
    estimate = None
    if not local and pid is not None:
        day = utc_day()
        for period, counts in call_balances(db, day, cfg).items():
            if not counts['remaining']:
                errors.append(period + '_call_limit')
        try:
            estimate = check_budget(db,p,pid,day,synthetic_messages(),PROBE_OUTPUT)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            errors.append('budget_or_price_not_ready')
    return local, errors, estimate


@router.get('')
def status(project_id: int | None = None):
    with SessionLocal() as db:
        if project_id is not None and not db.get(Project,project_id):
            raise HTTPException(404,'项目不存在')
        day = utc_day()
        quota = dict(day=day, calls=None, micros=None)
        try:
            quota['calls'] = call_balances(db, day, policy())
            if project_id is not None:
                quota['micros'] = balances(db, project_id, day)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            pass
        profiles=[]
        for p in db.scalars(select(AIProfile).order_by(AIProfile.id)).all():
            local,errors,estimate=gates(db,p,project_id)
            profiles.append(dict(profile_id=p.id,local=local,blockers=errors,
                synthetic_probe_eligible=local is False and not errors,
                estimate_usd=None if estimate is None else estimate/1000000))
        t=int(time.time())
        used=db.scalar(select(func.count()).select_from(ModelAttempt).where(ModelAttempt.reserved_at>=t-86400))
    try:
        c=config()
        repair=dict(enabled=True,model=c['model'],num_ctx=c['num_ctx'],max_output_tokens=c['max_output_tokens'])
    except HTTPException:
        repair=dict(enabled=False,model=None)
    return dict(quota=quota,project_id=project_id,profiles=profiles,repair=repair,repair_attempts_last_24h=used,
        cloud_enabled=os.getenv('UDF_ALLOW_CLOUD')=='1',model_busy=lock.locked(),
        network_checked=False,real_inference_verified=False,automatic_fallback=False,
        imported_cloud_allowed=False,production_ready=False)


async def tags():
    async with asyncio.timeout(8):
        async with httpx.AsyncClient(timeout=httpx.Timeout(5,connect=2),trust_env=False,follow_redirects=False) as client:
            async with client.stream('GET',TAGS_URL,headers={'Accept-Encoding':'identity'}) as r:
                r.raise_for_status()
                if r.headers.get('content-encoding','identity').lower()!='identity':
                    raise ValueError('encoding')
                raw=bytearray()
                async for part in r.aiter_raw(chunk_size=8192):
                    if len(raw)+len(part)>MAX_TAGS_BYTES: raise ValueError('size')
                    raw.extend(part)
    data=strict_json(bytes(raw))
    models=data['models']
    if not isinstance(models,list) or len(models)>1000 or any(not isinstance(x,dict) or not isinstance(x.get('name'),str) for x in models):
        raise ValueError('shape')
    return {x['name'] for x in models}


@router.post('/local-check')
async def local_check(body:LocalCheck):
    if not body.confirmed: raise HTTPException(409,'需要确认本机只读检测')
    if not lock.acquire(blocking=False): raise HTTPException(409,'模型繁忙')
    try:
        try:
            names=await tags()
        except (httpx.HTTPError,TimeoutError,ValueError,TypeError,KeyError,RecursionError):
            return dict(reachable=False,configured_model_present=None,inference_verified=False,source_sent=False)
        try: model=config()['model']
        except HTTPException: model=None
        return dict(reachable=True,configured_model_present=model in names if model else None,
            inference_verified=False,source_sent=False,offline_verified=False)
    finally: lock.release()


def checked(db,pid,profile_id):
    p=db.get(AIProfile,profile_id)
    if not db.get(Project,pid) or not p: raise HTTPException(404,'项目或模型不存在')
    local,errors,estimate=gates(db,p,pid)
    if local is not False or errors: raise HTTPException(409,dict(blockers=errors or ['cloud_profile_required']))
    return p,estimate


def config_fingerprint(p):
    # Never include actual key values or return raw policy configuration.
    keys=('UDF_ALLOW_CLOUD','UDF_CLOUD_ENDPOINTS','UDF_CREDENTIAL_BINDINGS','UDF_PROJECT_MODEL_GRANTS',
          'UDF_USD_BUDGET','UDF_DAILY_CLOUD_CALLS','UDF_MONTHLY_CLOUD_CALLS')
    return digest({'profile':profile_snapshot(p),'operator_policy':{k:os.getenv(k,'') for k in keys}})


@router.post('/projects/{pid}/profiles/{profile_id}/probe-preview')
def preview(pid:int,profile_id:int):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        p,estimate=checked(db,pid,profile_id)
        if db.scalar(select(func.count()).select_from(CloudProbe).where(CloudProbe.project_id==pid))>=100:
            raise HTTPException(409,'连接测试历史达到上限')
        t=int(time.time()); ident=secrets.token_hex(32)
        plan=dict(id=ident,project_id=pid,profile_id=profile_id,config_fingerprint=config_fingerprint(p),
            model=p.model,created_at=t,expires_at=t+TTL,estimate_micros=estimate,
            utc_day=utc_day(),max_output_tokens=PROBE_OUTPUT,source_sent=False)
        fp=digest(plan)
        db.add(CloudProbe(id=ident,project_id=pid,profile_id=profile_id,plan=canonical(plan),fingerprint=fp,state='pending'))
        db.add(AuditLog(action='model.probe_preview_r10b',target=str(pid),detail=fp));db.commit()
        return dict(id=ident,fingerprint=fp,profile_id=profile_id,model=p.model,destination_host=urlsplit(p.base_url).hostname,expires_at=t+TTL,estimate_usd=estimate/1000000,
            message=PROBE_TEXT,source_sent=False,production_ready=False)


@router.post('/projects/{pid}/profiles/{profile_id}/probe/{ident}')
async def run_probe(pid:int,profile_id:int,ident:str,body:Approval):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(CloudProbe,ident)
        if not row or row.project_id!=pid or row.profile_id!=profile_id: raise HTTPException(404,'连接测试不存在')
        p,estimate=checked(db,pid,profile_id)
        try:
            plan=json.loads(row.plan)
            actions=db.execute(select(AuditLog.action,AuditLog.detail).where(AuditLog.target==str(pid),
                AuditLog.action.in_(['model.probe_preview_r10b','model.probe_reserved_r10b','model.probe_finished_r10b']),
                AuditLog.detail.startswith(row.fingerprint)).order_by(AuditLog.id)).all()
            valid=(body.confirmed and row.state=='pending' and body.fingerprint==row.fingerprint==digest(plan)
                and canonical(plan)==row.plan and plan['id']==ident and plan['project_id']==pid and plan['profile_id']==profile_id
                and plan['created_at']<=int(time.time())<plan['expires_at']==plan['created_at']+TTL
                and plan['utc_day']==utc_day() and plan['config_fingerprint']==config_fingerprint(p)
                and plan['estimate_micros']==estimate and [tuple(a) for a in actions]==[('model.probe_preview_r10b',row.fingerprint)])
        except (ValueError,TypeError,KeyError): valid=False
        if not valid: raise HTTPException(409,'审批失效、已使用或配置变化')
        snapshot=SimpleNamespace(**profile_snapshot(p)); fp=row.fingerprint
        row.state='reserved';db.add(AuditLog(action='model.probe_reserved_r10b',target=str(pid),detail=fp));db.commit()
    state='failed_or_unknown'
    try:
        # Existing gateway independently checks all project, outbound, credential and budget gates.
        answer=await complete(snapshot,synthetic_messages(),PROBE_OUTPUT,project_id=pid)
        state='response_received' if isinstance(answer,str) and answer.strip() else 'failed_or_unknown'
    except Exception:
        pass  # Do not expose provider errors, content or keys.
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(CloudProbe,ident)
        if not row or row.state!='reserved' or row.fingerprint!=fp: raise HTTPException(409,'调用记录异常')
        row.state=state;db.add(AuditLog(action='model.probe_finished_r10b',target=str(pid),detail=fp+':'+state));db.commit()
    return dict(state=state,source_sent=False,probe_consumed=True,actual_cost_verified=False,
        model_quality_verified=False,production_ready=False)

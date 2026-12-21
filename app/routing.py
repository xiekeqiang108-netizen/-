"""Advisory model routing; no model calls or automatic cloud fallback."""
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import String, Text, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import AIProfile
from .model_gateway import local_endpoint, policy, ModelUsage
from datetime import datetime, timezone

router = APIRouter(prefix='/api/v36')
Task = Literal['requirements','architecture','coding','review','learning']
class Capability(BaseModel):
    tasks: list[Task] = Field(min_length=1,max_length=5)
    rating: int = Field(ge=1,le=5)
    input_usd_per_million: Decimal = Field(ge=0,le=100000,max_digits=12,decimal_places=6)
    output_usd_per_million: Decimal = Field(ge=0,le=100000,max_digits=12,decimal_places=6)

class ModelCapability(Base):
    __tablename__ = 'model_capability_v36'
    profile_id: Mapped[int] = mapped_column(primary_key=True)
    identity: Mapped[str] = mapped_column(String(700))
    config: Mapped[str] = mapped_column(Text)

def identity(p):
    return p.base_url+'\n'+p.model

@router.put('/capabilities/{pid}')
def configure(pid:int, payload:Capability, db:Session=Depends(get_db)):
    p=db.get(AIProfile,pid)
    if not p: raise HTTPException(404,'Unknown profile')
    db.merge(ModelCapability(profile_id=pid,identity=identity(p),config=payload.model_dump_json()))
    db.commit()
    return payload

class RouteRequest(BaseModel):
    task: Task
    minimum_rating: int = Field(default=1,ge=1,le=5)
    input_tokens: int = Field(ge=1,le=1000000)
    output_tokens: int = Field(ge=1,le=2048)
    allow_cloud: bool = False
    max_estimated_usd: Decimal = Field(default=Decimal('0'),ge=0,le=100000,max_digits=12,decimal_places=6)

@router.post('/recommend')
def recommend(req:RouteRequest, db:Session=Depends(get_db)):
    candidates=[]
    for c in db.scalars(select(ModelCapability)):
        p=db.get(AIProfile,c.profile_id)
        if not p or c.identity!=identity(p): continue
        try: local=local_endpoint(p.base_url)
        except ValueError: continue
        if not local and not (req.allow_cloud and policy()['cloud_enabled']): continue
        cfg=Capability.model_validate_json(c.config)
        if req.task not in cfg.tasks or cfg.rating<req.minimum_rating: continue
        cost=(req.input_tokens*cfg.input_usd_per_million+req.output_tokens*cfg.output_usd_per_million)/1000000
        if not local and cost>req.max_estimated_usd: continue
        candidates.append(dict(profile_id=p.id,model=p.model,local=local,rating=cfg.rating,estimated_usd=str(cost)))
    candidates.sort(key=lambda c:(not c['local'],-c['rating'],Decimal(c['estimated_usd']),c['profile_id']))
    return {'recommended':candidates[0] if candidates else None,'candidates':candidates,'advisory_only':True}

@router.get('/usage-summary')
def summary(db:Session=Depends(get_db)):
    day=datetime.now(timezone.utc).date().isoformat()
    rows=db.scalars(select(ModelUsage).where(ModelUsage.day==day)).all()
    return {'day_utc':day,'calls':len(rows),'cloud_calls':sum(r.cloud for r in rows),'prompt_tokens':sum(r.prompt_tokens for r in rows),'completion_tokens':sum(r.completion_tokens for r in rows),'uncertain_usage':sum(r.status!='success' for r in rows)}

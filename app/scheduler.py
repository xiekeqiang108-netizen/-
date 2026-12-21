"""Opt-in local draft scheduler. Interrupted claims require explicit offline recovery."""
import asyncio
import time
from sqlalchemy import String, Integer, ForeignKey, select, update, exists
from sqlalchemy.orm import Mapped, mapped_column, Session
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from .db import Base, SessionLocal, get_db
from .coordinator import QueueEntry, Advance, advance_internal
from .models import AIProfile
from .model_gateway import local_endpoint

router = APIRouter(prefix="/api/v31")
from .workflow_models import Schedule

class Authorize(BaseModel):
    profile_id: int
    approved: bool = False

@router.post("/schedule/{wid}")
def authorize(wid:int, p:Authorize, db:Session=Depends(get_db)):
    q=db.get(QueueEntry,wid); profile=db.get(AIProfile,p.profile_id)
    if not q or not profile: raise HTTPException(404,"Queue or profile missing")
    if not p.approved or not local_endpoint(profile.base_url): raise HTTPException(403,"Explicit local draft authorization required")
    if q.state!="queued" or db.get(Schedule,wid): raise HTTPException(409,"Not available")
    db.add(Schedule(workflow_id=wid,profile_id=p.profile_id)); db.commit()
    return {"state":"ready"}

@router.get("/schedule")
def schedules(db:Session=Depends(get_db)):
    return [{"workflow_id":s.workflow_id,"profile_id":s.profile_id,"state":s.state,"claimed_at":s.claimed_at} for s in db.scalars(select(Schedule))]

def claim(db):
    wid=db.scalar(select(Schedule.workflow_id).join(QueueEntry,QueueEntry.workflow_id==Schedule.workflow_id).where(Schedule.state=="ready",QueueEntry.state=="queued").order_by(QueueEntry.priority.desc(),Schedule.workflow_id).limit(1))
    if wid is None: return None
    n=db.execute(update(Schedule).where(Schedule.workflow_id==wid,Schedule.state=="ready", exists(select(QueueEntry.workflow_id).where(QueueEntry.workflow_id==wid, QueueEntry.state=="queued"))).values(state="running",claimed_at=int(time.time()))).rowcount
    db.commit()
    return wid if n else None

async def tick():
    with SessionLocal() as db:
        wid=claim(db)
        if wid is None: return False
        state="error"
        try:
            s=db.get(Schedule,wid); profile=db.get(AIProfile,s.profile_id)
            if not profile or not local_endpoint(profile.base_url): raise ValueError("Local profile required")
            result=await advance_internal(wid,Advance(profile_id=s.profile_id,include_knowledge=True),db)
            state="ready" if result["state"]=="queued" else "review_pending"
        except asyncio.CancelledError:
            db.rollback()
            raise
        except Exception:
            db.rollback()
        finally:
            db.execute(update(Schedule).where(Schedule.workflow_id==wid,Schedule.state=="running").values(state=state)); db.commit()
        return True

async def cycle():
    from .resources import admission
    from .autoflow import tick as auto_tick
    from .orchestration import tick as pipeline_tick
    from .repair_flow import tick as repair_tick
    for job, threaded in ((auto_tick, False), (pipeline_tick, True),
                          (repair_tick, False), (tick, False)):
        if not (await asyncio.to_thread(admission))["allowed"]:
            return False
        if threaded:
            await asyncio.to_thread(job)
        else:
            await job()
    return True


async def worker():
    while True:
        try:
            await cycle()
        except Exception:
            import logging
            logging.exception("Scheduler tick failed")
        await asyncio.sleep(3)

@router.post("/schedule/{wid}/retry")
def retry(wid:int,db:Session=Depends(get_db)):
    s=db.get(Schedule,wid); q=db.get(QueueEntry,wid)
    if not s or not q or s.state!="error" or q.state!="queued": raise HTTPException(409,"Inspect interrupted or unavailable job offline")
    s.state="ready"; db.commit(); return {"state":"ready"}

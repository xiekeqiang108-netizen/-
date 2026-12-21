"""Opt-in local model benchmark using synthetic fixed-answer tasks only."""
import hashlib
import json
import time
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import Text, select
from sqlalchemy.orm import Session, Mapped, mapped_column
from .db import Base, get_db
from .models import AIProfile, Project
from .model_gateway import complete, local_endpoint
from .project_policy import authorize_project

router = APIRouter(prefix='/api/v82')
SUITE = 'synthetic-development-v1'
CASES = (
    ('requirements', 'A requirement says title must be at most 68 characters and nonblank. Return JSON array of valid lengths from [0,1,68,69], assuming nonblank for positive lengths.', [1,68]),
    ('architecture', 'A depends on B; B depends on C. Return JSON array of build order, prerequisites first.', ['C','B','A']),
    ('coding', 'Return JSON integer: sum(x*x for x in range(5) if x%2==0).', 20),
    ('repair', 'To fix an inclusive upper bound of 68, replace the operator in len(s) < 68. Return only the JSON string of the corrected comparison operator.', '<='),
    ('review', 'Two stores each have order id 1. Return JSON array of column names for a composite primary key, store_id first then order_id.', ['store_id','order_id']),
    ('structured_output', 'Return only JSON object with keys approved (boolean false) and count (integer 2).', {'approved':False,'count':2}),
)

def identity(p):
    return hashlib.sha256(json.dumps([p.provider,p.base_url,p.model,p.api_key_env],ensure_ascii=False).encode()).hexdigest()

class Benchmark(Base):
    __tablename__='benchmark_v82'
    id: Mapped[int]=mapped_column(primary_key=True)
    project_id: Mapped[int]=mapped_column()
    profile_id: Mapped[int]=mapped_column()
    identity: Mapped[str]=mapped_column(Text)
    report: Mapped[str]=mapped_column(Text)

class Request(BaseModel):
    approved: StrictBool

@router.post('/projects/{project_id}/benchmark/{profile_id}')
async def run(project_id:int, profile_id:int, req:Request, db:Session=Depends(get_db)):
    p=db.get(AIProfile,profile_id)
    if not p or not db.get(Project,project_id): raise HTTPException(404,'Unknown project or profile')
    if not req.approved: raise HTTPException(403,'Explicit benchmark approval required')
    try:
        if not local_endpoint(p.base_url): raise ValueError()
        authorize_project(p,project_id,True)
    except ValueError: raise HTTPException(403,'Local authorized model required') from None
    fingerprint=identity(p)
    results=[]
    for dimension,prompt,expected in CASES:
        start=time.monotonic()
        try:
            db.refresh(p)
            if identity(p)!=fingerprint or not local_endpoint(p.base_url): raise ValueError()
            authorize_project(p,project_id,True)
            raw=await complete(p,[{'role':'user','content':prompt}],max_tokens=128,project_id=project_id)
            try:
                actual=json.loads(raw) if len(raw)<=8192 else None
                status='passed' if json.dumps(actual,sort_keys=True)==json.dumps(expected,sort_keys=True) else 'incorrect'
            except (ValueError, RecursionError): status='incorrect'
        except Exception: status='error'
        results.append({'dimension':dimension,'status':status,'seconds':round(time.monotonic()-start,3)})
        if status=='error': break
    report={'suite':SUITE,'timestamp':datetime.now(timezone.utc).isoformat(),'total':len(CASES),'passed':sum(r['status']=='passed' for r in results),'results':results,'complete':len(results)==len(CASES) and all(r['status']!='error' for r in results),'advisory_only':True}
    row=Benchmark(project_id=project_id,profile_id=profile_id,identity=fingerprint,report=json.dumps(report)); db.add(row); db.commit()
    return report

@router.get('/projects/{project_id}/benchmark/{profile_id}')
def history(project_id:int,profile_id:int,db:Session=Depends(get_db)):
    p=db.get(AIProfile,profile_id)
    if not p or not db.get(Project,project_id): raise HTTPException(404,'Unknown project or profile')
    rows=db.scalars(select(Benchmark).where(Benchmark.project_id==project_id,Benchmark.profile_id==profile_id).order_by(Benchmark.id.desc()).limit(50))
    return [dict(id=r.id,current=r.identity==identity(p),**json.loads(r.report)) for r in rows]

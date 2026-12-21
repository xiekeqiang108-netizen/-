"""Read-only operator overview; never expose credential values or raw configuration."""
import os,json
from datetime import datetime,timezone
from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy import select,func
from sqlalchemy.orm import Session
from .db import get_db
from .models import Project,AIProfile
from .budget import BudgetReservation,amount
from .model_gateway import local_endpoint,policy
from .project_policy import authorize_project
from .interruption import report
router=APIRouter(prefix='/api/v57')

@router.get('/projects/{pid}/overview')
def overview(pid:int,db:Session=Depends(get_db)):
    if not db.get(Project,pid): raise HTTPException(404,'Project not found')
    day=datetime.now(timezone.utc).date().isoformat()
    month=BudgetReservation.day.like(day[:7]+'-%')
    def used(*conditions):
        return db.scalar(select(func.coalesce(func.sum(BudgetReservation.micros),0)).where(*conditions))/1000000
    totals={'daily':used(BudgetReservation.day==day),'monthly':used(month),'project_monthly':used(month,BudgetReservation.project_id==pid)}
    try:
        cfg=json.loads(os.getenv('UDF_USD_BUDGET','{}'))
        limits={k:str(amount(v)) for k,v in [('daily',cfg['daily']),('monthly',cfg['monthly']),('project_monthly',cfg['projects'][str(pid)])]}
    except (ValueError,KeyError,TypeError,ArithmeticError): limits=None
    models=[]
    for p in db.scalars(select(AIProfile)):
        try:
            local=local_endpoint(p.base_url)
            authorize_project(p,pid,local)
            allowed=local or policy()['cloud_enabled']
        except (ValueError,TypeError): allowed=False
        models.append({'profile_id':p.id,'project_gate_allowed':allowed})
    return {'utc_day':day,'reserved_usd':totals,'limits_usd':limits,'model_project_gates':models,'running_counts':{k:len(v) for k,v in report(db).items()}}

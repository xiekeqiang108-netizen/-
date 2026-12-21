"""Evidence-bound, deterministic strategy suggestions; never auto-activate."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
import json
from sqlalchemy import select, Text, ForeignKey
from sqlalchemy.orm import Session, Mapped, mapped_column
from .db import Base, get_db
from .feedback import Feedback
from .learning import Lesson, evidence, valid_source
from .knowledge import Knowledge
from .quality import digest
from . import strategy

router = APIRouter(prefix='/api/v74/projects/{pid}/strategy-insights')
from .strategy_origin import GUIDANCE, StrategyOrigin, require_valid_origin

class Request(BaseModel):
    fingerprint: str

@router.get('/{role}')
def preview(pid:int,role:str,db:Session=Depends(get_db)):
    strategy.scope(db,pid,role)
    active=db.get(strategy.Active,(pid,role))
    sid=active.strategy_id if active else None
    current=strategy.checked(db,pid,role,sid) if sid is not None else None
    if current and not current.approved:
        raise HTTPException(409,'Unapproved active strategy')
    findings=[]
    lessons=db.scalars(select(Lesson).where(Lesson.project_id==pid,Lesson.status=='approved').order_by(Lesson.id))
    for lesson in lessons:
        k=db.get(Knowledge,lesson.knowledge_id) if lesson.knowledge_id else None
        if not k or k.status!='approved' or k.project_id not in (None,pid): continue
        try: h,_=evidence(db,pid,lesson.test_id)
        except HTTPException: continue
        if h!=lesson.evidence_hash or not valid_source(db,lesson,evidence): continue
        valid=[]
        for f in db.scalars(select(Feedback).where(Feedback.project_id==pid,Feedback.lesson_id==lesson.id).order_by(Feedback.id)):
            try: fh,level=evidence(db,pid,f.test_id)
            except HTTPException: continue
            if fh==f.evidence_hash and level==f.evidence_level=='runner_pass' and f.test_id!=lesson.test_id:
                valid.append([f.id,f.test_id,f.outcome,fh])
        negative=sum(v[2]=='unhelpful' for v in valid)
        positive=sum(v[2]=='helpful' for v in valid)
        if negative>=2 and negative>positive:
            findings.append({'lesson_id':lesson.id,'lesson_evidence':h,'feedback':valid})
    body=(current.body+'\n' if current else '')+GUIDANCE
    eligible=bool(findings) and len(body)<=2000 and (not current or GUIDANCE not in current.body)
    result={'project_id':pid,'role':role,'active':sid,'active_fingerprint':current.fingerprint if current else None,
            'findings':findings,'candidate':body if eligible else None,'eligible':eligible,
            'human_attributed':True,'causality_proven':False}
    return result|{'fingerprint':digest(result)}

@router.post('/{role}/draft')
def draft(pid:int,role:str,req:Request,db:Session=Depends(get_db)):
    p=preview(pid,role,db)
    if not p['eligible'] or req.fingerprint!=p['fingerprint']:
        raise HTTPException(409,'No eligible suggestion or evidence changed')
    body=p['candidate']; f=strategy.fingerprint(pid,role,body)
    existing=db.scalar(select(strategy.Strategy).where(strategy.Strategy.project_id==pid,strategy.Strategy.role==role,strategy.Strategy.fingerprint==f))
    if existing: raise HTTPException(409,'Identical strategy already exists')
    s=strategy.Strategy(project_id=pid,role=role,body=body,fingerprint=f)
    db.add(s); db.flush()
    snap={'strategy_fingerprint':f,'parent_id':p['active'],'parent_fingerprint':p['active_fingerprint'],'findings':p['findings']}
    db.add(StrategyOrigin(strategy_id=s.id,snapshot=json.dumps(snap),fingerprint=digest(snap)))
    db.commit(); db.refresh(s)
    return strategy.view(s)

"""Local, explicitly selected, revisioned knowledge. No automatic cloud transfer."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import String, Text, ForeignKey, select, or_, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .models import Project, now
from .audited_write import save_record, decision

from .knowledge_records import Knowledge, project, serialize

class Entry(BaseModel):
    kind: Literal['requirement','decision','error','preference','practice','background']
    title: str = Field(min_length=1,max_length=200)
    body: str = Field(min_length=1,max_length=12000)
    source: str = Field(min_length=1,max_length=300)
    global_scope: bool = False
    previous_id: int | None = None

router = APIRouter(prefix='/api/projects/{pid}/knowledge')


def visible(pid):
    return or_(Knowledge.project_id==pid, (Knowledge.project_id.is_(None) & Knowledge.status.in_(['approved','superseded'])))


def valid_lineage(db, entry):
    """Follow revision ancestry. Never treat a new revision as fresh evidence."""
    from .learning import Lesson, valid_source
    from .udf25.remediation_learning import valid_source as valid_observation
    seen = set()
    x = entry
    scope = entry.project_id
    while x is not None:
        if x.id in seen or len(seen) >= 256 or x.project_id != scope:
            return False
        seen.add(x.id)
        if not valid_observation(db,x):
            return False
        if x.status not in ('approved', 'superseded'):
            return False
        linked = list(db.scalars(select(Lesson).where(Lesson.knowledge_id == x.id)))
        if x.source.startswith('lesson:') and not linked:
            return False
        if any((scope is not None and lesson.project_id != scope) or
               (scope is None and lesson.evidence_level != 'runner_pass') or
               not valid_source(db, lesson) for lesson in linked):
            return False
        if x.previous_id is None:
            return True
        x = db.get(Knowledge, x.previous_id)
    return False

@router.post('')
def create(pid:int, data:Entry, db:Session=Depends(get_db)):
    project(db,pid)
    from .udf25.remediation_learning import PREFIX
    if data.source.startswith(PREFIX): raise HTTPException(409,'Reserved evidence source')
    scope=None if data.global_scope else pid
    if data.previous_id is not None:
        old=db.get(Knowledge,data.previous_id)
        if not old or old.project_id!=scope or old.status!='approved' or not valid_lineage(db,old): raise HTTPException(409,'Invalid revision base')
        if old.source.startswith(PREFIX): raise HTTPException(409,'Evidence observation is immutable')
        if db.scalar(select(Knowledge).where(Knowledge.previous_id==old.id)): raise HTTPException(409,'Revision already exists')
    x=Knowledge(project_id=pid,**data.model_dump(exclude={'global_scope'}),status='global_draft' if data.global_scope else 'draft')
    save_record(db, x, "knowledge.created", pid,
                duplicate=("knowledge_v26.previous_id", "该版本已有修订。"))
    return serialize(x)

@router.post('/{kid}/decision')
def decide(pid:int,kid:int,approved:bool,db:Session=Depends(get_db)):
    project(db,pid)
    x=db.scalar(select(Knowledge).where(Knowledge.id==kid,visible(pid)))
    if not x: raise HTTPException(404,'Knowledge not found')
    if x.status not in ('draft', 'global_draft') or x.project_id != pid:
        raise HTTPException(409, 'Not an owned draft')
    scope = None if x.status == 'global_draft' and approved else pid
    status = 'approved' if approved else 'rejected'
    with decision(db, x, pid, 'status', x.status,
                  dict(status=status, project_id=scope), 'knowledge.decision',
                  snapshot=('body','title','kind','source','previous_id')) as receipt:
        receipt.detail += f" scope={scope}"
        if approved and x.previous_id:
            old = db.get(Knowledge, x.previous_id, populate_existing=True)
            if not old or old.project_id != scope or old.status != 'approved' or not valid_lineage(db, old):
                raise HTTPException(409, 'Revision base changed')
            old.status = 'superseded'
    return serialize(x)

@router.get('')
def listing(pid:int,q:str=Query('',max_length=200),db:Session=Depends(get_db)):
    project(db,pid)
    stmt=select(Knowledge).where(visible(pid))
    if q: stmt=stmt.where(or_(Knowledge.title.contains(q,autoescape=True),Knowledge.body.contains(q,autoescape=True)))
    return [serialize(x) for x in db.scalars(stmt.order_by(Knowledge.id.desc()).limit(100))]

@router.get('/context')
def context(pid:int,q:str=Query('',max_length=200),budget:int=Query(6000,ge=100,le=12000),db:Session=Depends(get_db)):
    project(db,pid)
    stmt=select(Knowledge).where(visible(pid),Knowledge.status=='approved')
    if q: stmt=stmt.where(or_(Knowledge.title.contains(q,autoescape=True),Knowledge.body.contains(q,autoescape=True)))
    parts=[]; ids=[]; excluded=[]; used=0
    for x in db.scalars(stmt.order_by(Knowledge.project_id.is_(None),Knowledge.id.desc()).limit(100)):
        if not valid_lineage(db,x):
            excluded.append(x.id); continue
        part=f'[{x.id} | {x.kind} | {x.source}] {x.title}\n{x.body}\n'
        extra=len(part)+int(bool(parts))
        if used+extra>budget: continue
        parts.append(part); ids.append(x.id); used+=extra
    return {'context':'\n'.join(parts),'ids':ids,'budget_chars':budget,'local_only':True,'excluded_invalid_ids':excluded}

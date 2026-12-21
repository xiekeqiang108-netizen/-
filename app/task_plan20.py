"""Preview and explicitly accept a bounded task DAG, without running any task."""
from graphlib import TopologicalSorter
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select, text
from .db import SessionLocal
from .v15_models import ProjectArtifact
from .models import Task, TaskDependency, AuditLog
from .quality import digest
from .audited_write import audited
from .import_issues import require_development
from .outbound_policy import reject_credentials

router=APIRouter(prefix='/api/projects/{pid}/artifacts/{aid}')


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,str_strip_whitespace=True)


class Item(Strict):
    code: str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    title: str=Field(min_length=1,max_length=200)
    description: str=Field(max_length=4000)
    priority: Literal['high','medium','low']
    acceptance: str=Field(min_length=1,max_length=2000)
    depends_on: list[str]=Field(max_length=50)


class Plan(Strict):
    tasks: list[Item]=Field(min_length=1,max_length=100)


class Confirm(Strict):
    approved: StrictBool
    fingerprint: str=Field(pattern=r'^[0-9a-f]{64}$')


def unique(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError
    return result


def preview(db,pid,aid):
    require_development(db,pid)
    a=db.get(ProjectArtifact,aid)
    if not a or a.project_id!=pid or a.artifact_type!='tasks':
        raise HTTPException(404,'未找到本项目任务草案')
    from .selection20 import validate_binding
    validate_binding(db,a)
    if a.status not in ('draft','approved'):
        raise HTTPException(409,'草案已失效')
    try:
        if len(a.content)>200000:
            raise ValueError
        tasks=Plan.model_validate(json.loads(a.content,object_pairs_hook=unique)).tasks
        codes={t.code for t in tasks}
        if len({c.casefold() for c in codes})!=len(tasks):
            raise ValueError
        graph=TopologicalSorter()
        for t in tasks:
            reject_credentials(t.model_dump_json())
            deps=set(t.depends_on)
            if len(deps)!=len(t.depends_on) or not deps<=codes:
                raise ValueError
            graph.add(t.code,*t.depends_on)
        graph.prepare()
        levels=[]
        while graph.is_active():
            ready=sorted(graph.get_ready())
            levels.append(ready)
            graph.done(*ready)
    except (ValueError,RecursionError):
        raise HTTPException(422,'请检查任务字段、密钥、重复编号、缺失引用或循环依赖') from None
    if a.status=='approved':
        receipt=db.scalar(select(AuditLog).where(AuditLog.action=='ai.artifact_approved',
                          AuditLog.target==str(aid)).order_by(AuditLog.id.desc()))
        expected=digest([pid,aid,'draft',a.content])
        if not receipt or 'plan='+expected not in receipt.detail.split():
            raise HTTPException(409,'审批内容已变化或缺少旧版审批凭据，请重新生成任务草案')
    existing=set(db.scalars(select(Task.code).where(Task.project_id==pid)))
    if {x.casefold() for x in existing} & {x.casefold() for x in codes}:
        raise HTTPException(409,'已有相同任务编号，未重复写入')
    return dict(tasks=[t.model_dump() for t in tasks],levels=levels,status=a.status,
                fingerprint=digest([pid,aid,a.status,a.content]),execution_allowed=False)


@router.get('/task-plan')
def read(pid:int,aid:int):
    with SessionLocal() as db:
        return preview(db,pid,aid)


@router.post('/task-plan')
def accept(pid:int,aid:int,body:Confirm):
    if not body.approved:
        raise HTTPException(403,'需要人工批准')
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        plan=preview(db,pid,aid)
        if body.fingerprint!=plan['fingerprint'] or plan['status']!='approved':
            raise HTTPException(409,'请先审批草案并重新预览')
        with audited(db,'tasks.plan_imported',pid) as receipt:
            items={}
            for t in plan['tasks']:
                item=Task(project_id=pid,code=t['code'],title=t['title'],priority=t['priority'],
                          description=t['description']+'\n验收要求 '+t['acceptance'],status='todo')
                db.add(item)
                items[t['code']]=item
            db.flush()
            count=0
            for t in plan['tasks']:
                for dep in t['depends_on']:
                    db.add(TaskDependency(task_id=items[t['code']].id,depends_on_task_id=items[dep].id))
                    count+=1
            receipt.target=str(aid)
            receipt.detail+=' fingerprint='+body.fingerprint
        return dict(created=len(items),dependencies=count,execution_allowed=False)

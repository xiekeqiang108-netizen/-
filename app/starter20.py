"""Generate local, dependency-free review drafts. Never evaluate project input."""
import json
from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text
from .models import Task, TaskDependency, AuditLog
from .db import SessionLocal
from .selection20 import Artifact, validate_binding
from .quality import digest
from .udf25.new_project_draft import context, requirement

router=APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}')
ENTRY='''
if __name__ == "__main__":
    import sys
    sys.stdout.buffer.write(transform(sys.stdin.buffer.read().decode("utf-8-sig")).encode("utf-8"))
'''
SOURCES={
    'skeleton':'''def transform(text):
    """Replace this identity function with project-specific behavior."""
    return text
''',
    'unique':'''def transform(text):
    """Keep the first exact occurrence of each nonempty line in order."""
    rows = dict.fromkeys(line for line in text.splitlines() if line)
    return "".join(line + "\\n" for line in rows)
'''
}
CASES={
    'skeleton':[('hello','hello'),('','')],
    'unique':[('',''),('b\na\nb','b\na\n'),('猫\r\n猫\r\n狗','猫\n狗\n'),
              ('\n\n',''),('a\nA\na ','a\nA\na \n')]
}


def linked(db,pid,iid,aid):
    a=db.get(Artifact,aid)
    if not a or a.project_id!=pid or a.artifact_type!='tasks' or a.status!='approved':
        raise ValueError('未找到已批准任务')
    validate_binding(db,a)
    link=db.scalar(select(AuditLog).where(AuditLog.action=='selection.created',AuditLog.target==str(aid)))
    if not link:
        raise ValueError('缺少选型记录')
    record_id=int(dict(x.split('=',1) for x in link.detail.split())['selection'])
    info=json.loads(db.get(Artifact,record_id).content)
    if info['interview']!=iid:
        raise ValueError('选型不属于该需求')
    imported=db.scalar(select(AuditLog).where(AuditLog.action=='tasks.plan_imported',AuditLog.target==str(aid)))
    if not imported or 'fingerprint='+digest([pid,aid,'approved',a.content]) not in imported.detail.split():
        raise ValueError('请先写入待办')
    tasks=json.loads(a.content)['tasks']
    ids={}
    for t in tasks:
        r=db.scalar(select(Task).where(Task.project_id==pid,Task.code==t['code']))
        if not r or (r.title,r.priority,r.description)!=(t['title'],t['priority'],t['description']+'\n验收要求 '+t['acceptance']):
            raise ValueError('任务内容已变化')
        parents=set(db.scalars(select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id==r.id)))
        if parents!={ids[k] for k in t['depends_on']}:
            raise ValueError('任务依赖已变化')
        ids[t['code']]=r.id
    return info,tasks,ids


def build(db,pid,iid,aid,kind):
    if kind not in SOURCES:
        raise ValueError('模板不存在')
    requirement(db,pid,iid)
    info,tasks,ids=linked(db,pid,iid,aid)
    checks='import unittest\nfrom main import transform\n\nclass TestTransform(unittest.TestCase):\n'
    for n,(given,want) in enumerate(CASES[kind]):
        checks+=f'    def test_case_{n}(self):\n        self.assertEqual(transform({given!r}), {want!r})\n'
    readme=('# Python 3.12 · '+kind+'\n\n'
            'Review all files before running. No external dependencies.\n\n'
            'Tests: python -m unittest discover -s tests\n\n'
            'CLI: python main.py < input.txt > output.txt (UTF-8)\n\n'
            'Only a template. Review project requirements in UDF. Keep plan.json private.\n')
    plan=dict(project=pid,interview=iid,artifact=aid,task_ids=ids,selection=info,tasks=tasks)
    files={'main.py':SOURCES[kind]+ENTRY,'README.md':readme,'requirements.txt':'',
           'tests/test_main.py':checks,'plan.json':json.dumps(plan,ensure_ascii=False,indent=2)}
    paths=sorted(files)
    _,fp=context(db,pid,iid,paths)
    return dict(paths=paths,context_fingerprint=fp,starter_artifact=aid,starter_kind=kind,
                files=[dict(path=p,content=files[p]) for p in paths])


@router.get('/starter/{aid}/{kind}')
def generate(pid:int,iid:int,aid:int,kind:str):
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        try:
            return build(db,pid,iid,aid,kind)
        except (ValueError,KeyError):
            raise HTTPException(409,'请核对需求、已审批的选型任务编号与待办依赖') from None


def bind_starter(db,pid,iid,request):
    if request.model_attempt_id or request.modular_plan or not request.starter_artifact:
        raise ValueError('来源冲突')
    expected=build(db,pid,iid,request.starter_artifact,request.starter_kind)
    if expected['files']!=[x.model_dump() for x in request.files]:
        raise ValueError('模板内容已变化')
    return dict(source='starter_unverified',starter_artifact=request.starter_artifact,starter_kind=request.starter_kind)

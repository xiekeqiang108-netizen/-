"""Local technology decisions and their requirement-bound task drafts."""
import json
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from .db import SessionLocal
from .interview import Interview, hash_body, view
from .v15_models import ProjectArtifact as Artifact
from .models import AuditLog
from .outbound_policy import reject_credentials
from .quality import digest
from .audited_write import audited
from .import_issues import require_development

router = APIRouter(prefix='/api/projects/{pid}/selections')
TYPE = 'selection20n'


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    interview: int = Field(gt=0)
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    module: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=2, max_length=200)
    candidates: list[str] = Field(max_length=8)
    route: Literal['reuse','adapt','custom']
    repository: str = Field(max_length=150)
    commit: str = Field(max_length=40)
    license: str = Field(max_length=80)
    evidence: str = Field(min_length=6, max_length=800)
    boundary: str = Field(min_length=6, max_length=800)
    acceptance: str = Field(min_length=6, max_length=800)


def check(s):
    import re
    for name in s.candidates:
        if not re.fullmatch(r'[a-zA-Z0-9-]{1,39}/[a-zA-Z0-9._-]{1,100}',name) or name.split('/')[1] in ('.','..'):
            raise HTTPException(422,'仓库格式应为 owner/repo')
    if s.route=='custom':
        if s.repository or s.commit or s.license:
            raise HTTPException(422,'自研无需指定仓库版本')
    elif (s.repository not in s.candidates or not re.fullmatch('[a-f0-9]{40}',s.commit)
          or s.license.upper() in ('','NONE','NOASSERTION','UNKNOWN')):
        raise HTTPException(422,'请从候选中选择仓库，核对许可证并填写完整小写提交 SHA')
    try:
        reject_credentials(s.model_dump_json())
    except ValueError:
        raise HTTPException(422,'记录可能包含凭据，请先移除') from None


def current(db,pid):
    r=db.scalar(select(Interview).where(Interview.project_id==pid).order_by(Interview.id.desc()))
    if r and r.state=='approved' and hash_body(r.body)==r.fingerprint and not view(r)['missing']:
        return r.id,r.fingerprint
    return None


def stages(s,record_id):
    strategy={'reuse':'复用','adapt':'适配','custom':'自研'}[s.route]
    source=f'{s.repository}@{s.commit} · {s.license}' if s.repository else '自研'
    specs=[
        ('审查依赖与选型',source+'\n'+s.evidence,'核对功能差距、依赖、许可证及测试证据，记录审批结论'),
        ('定义模块接口',s.boundary,'明确输入输出、数据权限、失败返回及替换边界'),
        (strategy+'实现',source+'\n'+s.boundary,'隔离环境通过接口测试，记录版本和回退步骤'),
        ('回归与恢复',s.acceptance,'验证异常、权限和恢复，并保留测试结果'),
        ('项目验收',s.boundary,s.acceptance)]
    tasks=[]
    for i,(title,desc,accept) in enumerate(specs,1):
        tasks.append(dict(code=f'S{record_id}-{i}',title=f'{s.module} · {title}',
                          description=f'需求 #{s.interview} · 选型 #{record_id}\n{desc}',
                          priority='high' if i<3 else 'medium',acceptance=accept,
                          depends_on=[f'S{record_id}-{i-1}'] if i>1 else []))
    return json.dumps(dict(tasks=tasks),ensure_ascii=False)


def records(pid):
    return select(Artifact).where(Artifact.project_id==pid,Artifact.artifact_type==TYPE).order_by(Artifact.id.desc())


@router.get('')
def history(pid:int):
    with SessionLocal() as db:
        require_development(db,pid)
        key=current(db,pid)
        result=[]
        for r in db.scalars(records(pid).limit(100)):
            data=json.loads(r.content)
            result.append(dict(id=r.id,selection=data,requirements_current=key==(data['interview'],data['fingerprint'])))
        return result


@router.post('')
def register(pid:int,s:Selection):
    check(s)
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        require_development(db,pid)
        if current(db,pid)!=(s.interview,s.fingerprint):
            raise HTTPException(409,'最新需求未批准或已变化')
        for old in db.scalars(records(pid)):
            prev=json.loads(old.content)
            if prev['interview']==s.interview and prev['module'].casefold()==s.module.casefold():
                raise HTTPException(409,'本版需求的该模块已有选型，请查看历史记录')
        with audited(db,'selection.created',pid) as receipt:
            record=Artifact(project_id=pid,artifact_type=TYPE,status='recorded',title=s.module,content=s.model_dump_json())
            db.add(record)
            db.flush()
            draft=Artifact(project_id=pid,artifact_type='tasks',title=s.module,model_name=f'选型 #{record.id}',
                           content=stages(s,record.id),status='draft')
            db.add(draft)
            db.flush()
            receipt.target=str(draft.id)
            receipt.detail+=f' selection={record.id} binding='+digest([pid,record.content,draft.content])
            result=dict(record=record.id,draft=draft.id,execution_allowed=False)
        return result


def validate_binding(db,draft):
    receipt=db.scalar(select(AuditLog).where(AuditLog.action=='selection.created',AuditLog.target==str(draft.id)))
    if not receipt and not draft.model_name.startswith('选型 #'):
        return
    pid=draft.project_id
    if receipt:
        parts=dict(part.split('=',1) for part in receipt.detail.split() if '=' in part)
        record=db.scalar(records(pid).where(Artifact.id==parts.get('selection')))
        if record and parts.get('binding')==digest([pid,record.content,draft.content]):
            data=json.loads(record.content)
            if current(db,pid)==(data['interview'],data['fingerprint']):
                return
    raise HTTPException(409,'选型凭据或需求已变化，请重新评审')

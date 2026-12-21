"""R10E: approved ordinary-project requirements -> review-only source ZIP.
No model call, filesystem extraction, dependency install, execution or delivery.
"""
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Annotated
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, LargeBinary, Text, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import Project, AuditLog
from ..interview import Interview, hash_body, report
from ..import_issues import require_development
from ..outbound_policy import authorize_payload
from ..project_import import canonical
from .workspace import inventory, sha

router = APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}')
ACTION = 'new_project.candidate_saved_r10e'
REQUIRED = {'main.py', 'README.md', 'requirements.txt'}
SUFFIXES = {'.py', '.md', '.txt', '.json', '.toml', '.html', '.css', '.js', '.sql'}
MAX_TOTAL = 64000
Hash = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
PathText = Annotated[str, Field(min_length=1, max_length=180)]

class NewProjectSnapshot(Base):
    __tablename__ = 'new_project_snapshot_r10e'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    interview_id: Mapped[int] = mapped_column(ForeignKey('interviews_v33.id'), primary_key=True)
    requirement_hash: Mapped[str] = mapped_column(Text)
    record: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)

class Paths(BaseModel):
    model_config = ConfigDict(extra='forbid')
    paths: list[PathText] = Field(min_length=3, max_length=24)

class Source(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: PathText
    content: str = Field(max_length=20000)

class Draft(Paths):
    starter_artifact: int | None = Field(default=None,strict=True,gt=0)
    starter_kind: str | None = Field(default=None,max_length=20)
    context_fingerprint: Hash
    model_attempt_id: Hash | None = None
    modular_plan: Hash | None = None
    files: list[Source] = Field(min_length=3, max_length=24)

class Save(Draft):
    approval: Hash
    confirmed: bool = Field(strict=True)


def digest(obj):
    return sha(canonical(obj).encode('utf-8'))


def requirement(db,pid,iid):
    project=db.get(Project,pid)
    if not project: raise HTTPException(404,'项目不存在')
    require_development(db,pid)
    row=db.get(Interview,iid)
    if not row or row.project_id!=pid: raise HTTPException(404,'需求不存在')
    latest=db.scalar(select(Interview.id).where(Interview.project_id==pid).order_by(Interview.id.desc()).limit(1))
    if project.status!='active' or latest!=iid or row.state!='approved' or hash_body(row.body)!=row.fingerprint:
        raise ValueError('仅当前已批准且完整的普通项目需求可生成草案')
    data=json.loads(row.body)
    if report(data): raise ValueError('需求不完整')
    return row,data


def scope(paths):
    if len({p.casefold() for p in paths})!=len(paths) or not REQUIRED<=set(paths):
        raise ValueError('必须包含 main.py、README.md、requirements.txt，且路径不能重复')
    folded={p.casefold() for p in paths}
    for path in paths:
        parts=path.split('/')
        if len(parts)>6 or any(not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}',p) or p.endswith('.') or p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} or p.casefold() in {'venv','node_modules','__pycache__','data','backups'} for p in parts):
            raise ValueError('不安全的文件路径')
        if PurePosixPath(path).suffix not in SUFFIXES or any(str(p).casefold() in folded for p in PurePosixPath(path).parents):
            raise ValueError('不支持的文件类型或文件目录冲突')
    return sorted(paths)


def context(db,pid,iid,paths):
    row,data=requirement(db,pid,iid)
    payload={'protocol':'r10e-new-project-draft-v1','project_id':pid,'interview_id':iid,'requirement_hash':row.fingerprint,'requirements':data,'paths':scope(paths),'limits':{'files':24,'total_utf8_bytes':MAX_TOTAL,'file_chars':20000}}
    authorize_payload([{'role':'user','content':canonical(payload)}])
    return payload,digest(payload)


def make_candidate(payload,request):
    if sorted(f.path for f in request.files)!=payload['paths']:
        raise ValueError('草案必须准确包含白名单中的全部文件')
    contents={f.path:f.content for f in request.files}
    if not contents['main.py'].strip() or not contents['README.md'].strip(): raise ValueError('入口和说明不能为空')
    total=0
    for path,content in contents.items():
        total+=len(content.encode('utf-8'))
        if total>MAX_TOTAL or '\x00' in content: raise ValueError('源码大小超限或非法字符')
        if path.endswith('.py'):
            try: compile(content,path,'exec')
            except (SyntaxError,ValueError,RecursionError): raise ValueError('Python 语法检查失败') from None
        authorize_payload([{'role':'user','content':content}])
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
        for path in sorted(contents):
            info=zipfile.ZipInfo(path); info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,contents[path].encode('utf-8'))
    raw=stream.getvalue()
    return raw,inventory(raw)


def existing(db,pid,iid):
    row=db.get(NewProjectSnapshot,(pid,iid))
    target=f'{pid}:{iid}'
    audits=db.scalars(select(AuditLog).where(AuditLog.action==ACTION,AuditLog.target==target)).all()
    if not row:
        if audits: raise ValueError('候选历史缺失')
        return None
    record=json.loads(row.record)
    if (len(audits)!=1 or audits[0].detail!=digest(record) or record['project_id']!=pid or record['interview_id']!=iid or record['requirement_hash']!=row.requirement_hash or record['revision']!=sha(row.snapshot) or record['files']!=inventory(row.snapshot)):
        raise ValueError('候选历史完整性检查失败')
    if record.get("source")=="local_model_unverified":
        from .new_project_model import verify_saved
        verify_saved(db,pid,iid,record)
    if record.get("source")=="modular_local_model_unverified":
        from .modular_generation import verify_saved
        verify_saved(db,pid,iid,record)
    return row,record


def operate(pid,iid,request,mode):
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            requirement_row,_=requirement(db,pid,iid)
            previous=existing(db,pid,iid)
            if previous and previous[0].requirement_hash!=requirement_row.fingerprint: raise ValueError('需求指纹已改变')
            if mode=='status': return {'saved':bool(previous),'candidate':previous[1] if previous else None,'production_ready':False}
            if mode=='download':
                if not previous: raise HTTPException(404,'未保存候选源码')
                return Response(previous[0].snapshot,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="udf-new-project-review-only.zip"','Cache-Control':'no-store'})
            if previous: raise ValueError('该需求已保存候选；不得覆盖，请创建新版需求')
            payload,fp=context(db,pid,iid,request.paths)
            if mode=='context':
                return {'context':payload,'context_fingerprint':fp,'instruction':'手动提供完整文件内容；返回 JSON 对象，含 paths、context_fingerprint、files（每项 path、content）。只允许白名单，不要写真实凭据；不执行、不安装。README 说明手工启动及测试方式。生成内容未验证。','model_called':False,'execution_allowed':False}
            if request.context_fingerprint!=fp: raise ValueError('需求或文件白名单已变化')
            raw,files=make_candidate(payload,request)
            record={'project_id':pid,'interview_id':iid,'requirement_hash':payload['requirement_hash'],'context_fingerprint':fp,'revision':sha(raw),'files':files,'syntax_only':True,'source':'manual_unverified','model_called':False,'execution_allowed':False,'delivery_allowed':False,'production_ready':False}
            from .modular_generation import frozen, bind
            if frozen(db,pid,iid):
                if request.modular_plan is None: raise ValueError("模块计划已冻结，请通过批次合并保存")
                record.update(bind(db,pid,iid,request,record["revision"]))
                record.update(source="modular_local_model_unverified",model_called=True)
            elif request.modular_plan is not None: raise ValueError("没有模块计划")
            if request.model_attempt_id is not None:
                from .new_project_model import bind_receipt
                record.update(bind_receipt(db,pid,iid,request,record["revision"],fp))
                record.update(source="local_model_unverified",model_called=True)
            if request.starter_artifact is not None or request.starter_kind is not None:
                from ..starter20 import bind_starter
                record.update(bind_starter(db,pid,iid,request))
            approval=digest(record)
            if mode=='save':
                if not request.confirmed or request.approval!=approval: raise ValueError('审批未确认或草案已变化')
                db.add(NewProjectSnapshot(project_id=pid,interview_id=iid,requirement_hash=payload['requirement_hash'],record=canonical(record),snapshot=raw))
                db.add(AuditLog(action=ACTION,target=f'{pid}:{iid}',detail=approval)); db.commit()
            return {**record,'approval':approval,'saved':mode=='save'}
    except IntegrityError: raise HTTPException(409,'候选记录冲突') from None
    except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile): raise HTTPException(409,'需求、源码或历史记录未通过校验；请检查白名单、语法、敏感数据及审批') from None

@router.get('')
def status(pid:int,iid:int): return operate(pid,iid,None,'status')
@router.post('/context')
def export_context(pid:int,iid:int,request:Paths): return operate(pid,iid,request,'context')
@router.post('/preview')
def preview(pid:int,iid:int,request:Draft): return operate(pid,iid,request,'preview')
@router.post('/save')
def save(pid:int,iid:int,request:Save): return operate(pid,iid,request,'save')
@router.get('/download')
def download(pid:int,iid:int): return operate(pid,iid,None,'download')

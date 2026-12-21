"""Owner-approved, non-executable import snapshot. All persistent writes in one DB transaction."""
import hashlib
from pathlib import PurePosixPath
import io
import json
import zipfile

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import ForeignKey, LargeBinary, String, Text, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from . import project_inspection as inspection
from .db import Base, ROOT, SessionLocal
from .models import AuditLog, Project
from .path_guard import project_path

router = APIRouter(prefix='/api/project-inspection')


class ImportedBaseline(Base):
    __tablename__ = 'imported_baselines_r19'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    plan_json: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def prepare(raw, name, slug):
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 160 or name != name.strip() or any(ord(c)<32 or ord(c)==127 for c in name):
        raise ValueError('Invalid project name')
    project_path(ROOT, slug, fresh=True)
    report = inspection.inspect_archive(raw)
    # Skip all paths not inspected completely and any detected sensitive text.
    excluded = {v['path'] for v in report['skipped']}
    excluded.update(v['path'] for v in report['findings'] if v['code']=='POSSIBLE_SENSITIVE_CONTENT')
    selected = {p: h for p,h in report['file_sha256'].items() if p not in excluded}
    if not selected:
        raise ValueError('No eligible source files')
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(result,'w',zipfile.ZIP_STORED) as dest:
        for path, expected in sorted(selected.items()):
            with source.open(path) as member:
                data = member.read(inspection.MAX_FILE+1)
            if len(data)>inspection.MAX_FILE or digest(data)!=expected:
                raise ValueError('Source changed')
            # Do not preserve permissions, links or ZIP member metadata.
            dest.writestr(zipfile.ZipInfo(path),data)
    snapshot = result.getvalue()
    plan = {'schema':1, 'name':name, 'slug':slug, 'report':report,
            'selected_sha256':selected, 'excluded_paths':sorted(excluded),
            'snapshot_sha256':digest(snapshot), 'snapshot_bytes':len(snapshot),
            'mode':'inspection_only', 'production_ready':False}
    return plan, digest(canonical(plan).encode()), snapshot


def _available(db, plan):
    if db.scalar(select(Project.id).where((Project.name==plan['name']) | (Project.slug==plan['slug']))) is not None:
        raise HTTPException(409,'项目名称或标识已存在')


def workspace_preview(snapshot):
    """Use the real downstream validator without executing or persisting files."""
    from .udf25.workspace import inventory, ALLOWED, MAX_BYTES
    try:
        inventory(snapshot)
        return dict(compatible=True, message="候选目录格式检查通过，未验证可运行性或业务正确性。")
    except ValueError:
        with zipfile.ZipFile(io.BytesIO(snapshot)) as z:
            entries = z.infolist()
            unsupported = [e.filename for e in entries if PurePosixPath(e.filename).suffix.lower() not in ALLOWED]
            oversized = [e.filename for e in entries if e.file_size > 1024 * 1024]
        return dict(compatible=False, unsupported=unsupported, oversized=oversized,
                    exceeds_limit=len(snapshot)>MAX_BYTES or sum(e.file_size for e in entries)>MAX_BYTES,
                    message="仅可登记审查。当前快照无法进入候选整改，请检查路径、文件类型、单文件 1 MiB 和总量 8 MiB 限制。")


def preview_coverage(plan):
    from .review_limits import MAX_CONTEXT
    report = plan["report"]
    chosen = sorted(plan["selected_sha256"])
    return dict(python_analyzed=report["python_files_analyzed"],
                other_text_only=[p for p in chosen if not p.lower().endswith(".py")],
                skipped_or_filtered=plan["excluded_paths"],
                notice=f"语法分析限 Python。自动修复仅支持选中的 .py 文件，单文件与总上下文另受 {MAX_CONTEXT} 限制。未执行导入代码或验证业务。")


def import_action(raw, name, slug, approval=None):
    try:
        plan, fingerprint, snapshot = prepare(raw,name,slug)
    except (ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError):
        raise HTTPException(400,'源码包或项目标识无效，或无可保存文件') from None
    with SessionLocal() as db:
        _available(db,plan)
        if approval is None:
            return {'plan':plan,'approval_fingerprint':fingerprint,'workspace_check':workspace_preview(snapshot),'coverage':preview_coverage(plan)}
        if approval != fingerprint:
            raise HTTPException(409,'预览审批指纹不匹配，请重新预览')
        try:
            project = Project(name=name,slug=slug,status='import_review',description='已有软件只读审查：源码基线保存在数据库，尚未建立可执行工作区。')
            db.add(project)
            db.flush()
            pid=project.id
            db.add(ImportedBaseline(project_id=pid,plan_json=canonical(plan),fingerprint=fingerprint,snapshot=snapshot))
            db.add(AuditLog(action='project.import_review',target=slug,detail=fingerprint))
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409,'项目冲突，未完成导入') from None
        return {'project_id':pid,'status':'import_review','approval_fingerprint':fingerprint,'plan':plan}


async def _receive(request, name, slug, approval):
    if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/zip':
        raise HTTPException(415,'请上传 ZIP 文件')
    if not inspection._slot.acquire(blocking=False):
        raise HTTPException(409,'已有项目检查正在进行')
    try:
        data=bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk)>inspection.MAX_ARCHIVE:
                raise HTTPException(413,'ZIP 超过 25 MB')
            data.extend(chunk)
        result=await run_in_threadpool(import_action,bytes(data),name,slug,approval)
        return JSONResponse(result,headers={'Cache-Control':'no-store'})
    finally:
        inspection._slot.release()


@router.post('/import-preview')
async def import_preview(request: Request, name: str=Query(min_length=2,max_length=160), slug: str=Query(min_length=2,max_length=160)):
    return await _receive(request,name,slug,None)


@router.post('/register')
async def register(request: Request, name: str=Query(min_length=2,max_length=160), slug: str=Query(min_length=2,max_length=160), approval: str=Query(pattern=r'^[a-f0-9]{64}$')):
    return await _receive(request,name,slug,approval)


def read_baseline(project_id):
    with SessionLocal() as db:
        project=db.get(Project,project_id)
        row=db.get(ImportedBaseline,project_id)
        if project is None or row is None:
            raise HTTPException(404,'未找到导入基线')
        try:
            plan=json.loads(row.plan_json)
            if digest(canonical(plan).encode())!=row.fingerprint or plan['slug']!=project.slug or plan['name']!=project.name or digest(row.snapshot)!=plan['snapshot_sha256'] or len(row.snapshot)!=plan['snapshot_bytes']:
                raise ValueError('Baseline integrity mismatch')
            return {'project_id':project_id,'status':project.status,'approval_fingerprint':row.fingerprint,'plan':plan},row.snapshot
        except (ValueError,KeyError,TypeError):
            raise HTTPException(409,'导入基线完整性或项目身份异常') from None


@router.get('/projects/{project_id}/baseline')
def baseline(project_id: int):
    result,_=read_baseline(project_id)
    return JSONResponse(result,headers={'Cache-Control':'no-store'})


@router.get('/projects/{project_id}/snapshot')
def download(project_id: int):
    _,snapshot=read_baseline(project_id)
    return Response(snapshot,media_type='application/zip',headers={'Cache-Control':'no-store','Content-Disposition':f'attachment; filename="udf-import-{project_id}.zip"','X-Content-Type-Options':'nosniff'})

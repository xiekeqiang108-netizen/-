"""UDF 25 cumulative workspace adapter.

R02 binds the review workspace to the primary UDF SQLite transaction.
Only authenticated owner requests reach these routes through OwnerBoundary.
Snapshots are review-only; this adapter never executes imported code.
"""
import os
import re
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from starlette.responses import Response

from ..db import DATA_DIR
from starlette.concurrency import run_in_threadpool
from .workspace import MAX_BYTES
from .primary_workspace import operation
from .route_guards import _legacy_guard, _map_error, bind_workspace_path

router = APIRouter(prefix="/api/project-inspection/projects")
WORKSPACE_DB_PATH = Path(os.getenv("UDF25_WORKSPACE_DB", str(DATA_DIR / "udf25_workspace.db")))
bind_workspace_path(lambda: WORKSPACE_DB_PATH)
_workspace = None
_revision_re = re.compile(r"^[0-9a-f]{64}$")


def _operation(*args, **kwargs):
    _legacy_guard()
    return operation(*args, **kwargs)


async def _zip_body(request: Request) -> bytes:
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media != "application/zip":
        raise HTTPException(415, "请使用 application/zip 上传候选源码")
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) > MAX_BYTES:
                raise HTTPException(413, "候选源码包超过 8 MiB 限制")
        except ValueError:
            raise HTTPException(400, "无效的 Content-Length") from None
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "候选源码包超过 8 MiB 限制")
        data.extend(chunk)
    return bytes(data)


@router.post("/{project_id}/remediation-tasks/{issue_id}/workspace/preview")
async def preview_workspace(project_id: int, issue_id: str, request: Request):
    raw = await _zip_body(request)
    try:
        return await run_in_threadpool(_operation, project_id, issue_id, "preview", candidate=raw)
    except Exception as exc:
        _map_error(exc)


@router.post("/{project_id}/remediation-tasks/{issue_id}/workspace")
async def save_workspace(
    project_id: int,
    issue_id: str,
    request: Request,
    x_udf_approval: str = Header(default="", alias="X-UDF-Approval"),
):
    if not _revision_re.fullmatch(x_udf_approval):
        raise HTTPException(422, "缺少有效的 X-UDF-Approval 指纹")
    raw = await _zip_body(request)
    try:
        return await run_in_threadpool(_operation, project_id, issue_id, "save", candidate=raw, approval=x_udf_approval)
    except HTTPException:
        raise
    except Exception as exc:
        _map_error(exc)


@router.get("/{project_id}/remediation-tasks/{issue_id}/workspace")
def list_workspace(project_id: int, issue_id: str):
    try:
        return _operation(project_id, issue_id, "list")
    except Exception as exc:
        _map_error(exc)


@router.get("/{project_id}/remediation-tasks/{issue_id}/workspace/{revision}")
def download_workspace(project_id: int, issue_id: str, revision: str):
    if not _revision_re.fullmatch(revision):
        raise HTTPException(422, "无效的版本指纹")
    try:
        raw = _operation(project_id, issue_id, "read", revision=revision)
    except Exception as exc:
        _map_error(exc)
    return Response(
        content=raw,
        media_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="udf-workspace-{project_id}-{revision[:12]}.zip"',
            "X-Content-Type-Options": "nosniff",
        },
    )

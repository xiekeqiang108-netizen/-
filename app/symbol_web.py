"""Owner-only metadata for registered imports, never a client-selected filesystem."""
import hashlib
import sqlite3
from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from .db import DATA_DIR
from .project_import import read_baseline
from .project_inspection import _slot
from .startup_preflight import safe_path
from .symbol_workflow import analyze_project

router = APIRouter(prefix='/api/project-inspection')


class Target(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    path: str = Field(min_length=1, max_length=1024)
    name: str = Field(min_length=1, max_length=256)
    line: int = Field(gt=0)


class Query(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    target: Target | None = None
    snapshot: str | None = None
    limit: int = Field(default=40, ge=1, le=100)


def cache_path(pid):
    folder = safe_path(DATA_DIR / 'symbol-cache')
    folder.mkdir(mode=0o700, exist_ok=True)
    db = folder / f'{pid}.sqlite'
    for suffix in ('', '-journal', '-wal', '-shm'):
        item = safe_path(str(db) + suffix)
        if item.exists() and (not item.is_file() or item.stat().st_nlink != 1):
            raise ValueError('缓存路径异常')
    return db


@router.post('/projects/{pid}/symbol-analysis')
def symbols(query: Query, pid: int = Path(gt=0, le=2**63-1)):
    if not _slot.acquire(blocking=False):
        raise HTTPException(429, '正在检查项目，请稍后重试')
    try:
        meta, raw = read_baseline(pid)
        key = hashlib.sha256(f"{pid}:{meta['approval_fingerprint']}".encode()).hexdigest()
        if (query.target or query.snapshot is not None) and query.snapshot != key:
            raise HTTPException(409, '请重新读取当前项目的定义列表')
        args = dict(target=query.target.model_dump() if query.target else None, limit=query.limit)
        try:
            db = cache_path(pid)
        except (OSError, ValueError):
            db = None
        try:
            result = analyze_project(raw, cache_db=db, project=str(pid) if db else None, **args)
        except sqlite3.DatabaseError:
            result = analyze_project(raw, **args)
        index = result.pop('index')
        definitions = [dict(path=f['path'], name=s['name'], line=s['line'])
                       for f in index['files'] for s in f['symbols']
                       if len(s['name']) <= 256 and len(f['path']) <= 1024]
        result.update(project_id=pid, snapshot=key, files=len(index['files']),
                      skipped=len(index['skipped']), unsupported=index['unsupported_source_files'],
                      partial=index['partial'] or len(definitions) != sum(len(f['symbols']) for f in index['files']),
                      definitions=[] if query.target else definitions)
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})
    except (ValueError, RecursionError):
        raise HTTPException(422, '无法分析该基线或未找到指定定义') from None
    finally:
        _slot.release()

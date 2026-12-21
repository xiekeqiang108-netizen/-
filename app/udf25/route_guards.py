"""Shared workspace safety policy, independent of API route registration."""
import os
import sqlite3
import zipfile
from pathlib import Path
from fastapi import HTTPException
from ..db import DATA_DIR


def _workspace_path():
    return Path(os.getenv("UDF25_WORKSPACE_DB", str(DATA_DIR / "udf25_workspace.db")))


def bind_workspace_path(provider):
    # Preserve the existing router configuration override without importing routes.
    global _workspace_path
    _workspace_path = provider


def _legacy_guard():
    # Never silently abandon snapshots written by R01. Keep original file intact.
    for path in {_workspace_path(), DATA_DIR / 'udf25_workspace.db'}:
        if path.exists():
            raise HTTPException(409, '检测到R01独立工作区数据库；请保留原文件，待专项迁移后再使用R02工作区')


def _map_error(exc: Exception):
    if isinstance(exc, PermissionError):
        raise HTTPException(403, "无权访问此整改工作区") from None
    if isinstance(exc, (sqlite3.IntegrityError, FileNotFoundError)):
        raise HTTPException(409, '候选工作区记录冲突或不存在') from None
    if isinstance(exc, (ValueError, zipfile.BadZipFile)):
        raise HTTPException(409, str(exc)) from None
    raise exc



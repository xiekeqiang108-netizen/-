"""Read-only diagnostics and offline database maintenance."""
from contextlib import closing
import shutil
import sqlite3
import sys
from pathlib import Path
from fastapi import APIRouter
from .db import DB_PATH

router = APIRouter(prefix='/api/v29')

def inspect_database(path: Path):
    if not path.is_file():
        return {'status': 'missing'}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
            result = db.execute('PRAGMA quick_check').fetchall()
            return {'status': 'ok' if result == [('ok',)] else 'failed',
                    'tables': db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]}
    except sqlite3.Error:
        return {'status': 'failed'}

@router.get('/diagnostics')
def diagnostics():
    return {'python': sys.version.split()[0], 'database': inspect_database(DB_PATH),
            'git_on_path': bool(shutil.which('git')), 'docker_on_path': bool(shutil.which('docker')),
            'docker_runtime_verified': False, 'free_disk_bytes': shutil.disk_usage(DB_PATH.parent).free}

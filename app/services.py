import os, re, shutil, subprocess, sqlite3, tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session
from .db import DB_PATH, ROOT
from .models import AuditLog, Project
from .path_guard import linked
from .offline_source import inspect, isolated

BACKUP_DIR = ROOT / "backups"
BACKUP_DIR.mkdir(exist_ok=True)


def audit(db: Session, action: str, target: str = "", detail: str = ""):
    db.add(AuditLog(action=action, target=target, detail=detail))
    db.commit()


def create_backup() -> Path:
    if linked(BACKUP_DIR) or linked(DB_PATH): raise ValueError("Linked database or backup directory denied")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    destination = BACKUP_DIR / f"udf_{stamp}.db"
    # SQLite online backup API provides a consistent snapshot while the app is running.
    if not DB_PATH.is_file() or DB_PATH.stat().st_nlink != 1 or not DB_PATH.stat().st_size:
        raise ValueError("Expected independent nonempty source")
    with tempfile.TemporaryDirectory(prefix='backup-stage-', dir=BACKUP_DIR) as temp:
        staged = Path(temp)/'snapshot.db'
        with closing(sqlite3.connect(DB_PATH.absolute().as_uri()+'?mode=ro', uri=True)) as src, closing(sqlite3.connect(staged)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchall() != [('ok',)] or dst.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Backup integrity check failed")
        # Publish only after all handles are closed. Refuse a filename collision.
        if os.name == 'nt':
            staged.rename(destination)
        else:
            os.link(staged,destination)
            staged.unlink()
    return destination


def restore_backup(filename: str) -> Path:
    # Only accept a basename inside the managed backup directory.
    if Path(filename).name != filename or not re.fullmatch(r"udf_[0-9]{8}_[0-9]{6}(?:_[0-9]{6})?\.db", filename):
        raise ValueError("Invalid backup filename")
    source = BACKUP_DIR / filename
    if linked(BACKUP_DIR) or linked(source) or linked(DB_PATH): raise ValueError("Linked database or backup denied")
    if not source.is_file():
        raise FileNotFoundError("Backup not found")
    # Validate a separate staging copy before touching the live database. Do not
    # reactivate credentials that may have been revoked since the snapshot.
    if source.stat().st_nlink != 1 or (DB_PATH.exists() and DB_PATH.stat().st_nlink != 1):
        raise ValueError("Hard-linked database or backup denied")
    safety = BACKUP_DIR / f"pre_restore_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}.db"
    _, live_before = inspect(DB_PATH)
    with tempfile.TemporaryDirectory(prefix="restore-stage-", dir=BACKUP_DIR) as temp:
        staged = Path(temp) / 'candidate.db'
        with isolated(source) as (copy, original), closing(sqlite3.connect(copy.absolute().as_uri()+'?mode=ro', uri=True)) as src, closing(sqlite3.connect(staged)) as dst:
            src.backup(dst)
        with closing(sqlite3.connect(staged)) as check:
            if check.execute("PRAGMA integrity_check").fetchall() != [('ok',)]:
                raise ValueError("Backup database failed integrity check")
            with check:
                tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not any(not t.startswith('sqlite_') for t in tables):
                    raise ValueError('Backup has no application tables')
                if 'members_v85' in tables:
                    count = check.execute("UPDATE members_v85 SET enabled=0 WHERE enabled != 0").rowcount
                    # Preserve historical membership records for investigation, but
                    # all restored member identities are disabled, without exception.
                    if check.execute("SELECT 1 FROM members_v85 WHERE enabled IS NOT 0 LIMIT 1").fetchone():
                        raise ValueError("Restored member credentials not disabled")
                    check.execute("INSERT INTO audit_logs(action,target,detail,created_at) VALUES(?,?,?,?)",
                        ('member_restore_disable_all', 'restore', f'actor=offline-owner; disabled={count}', datetime.now(timezone.utc).isoformat()))
            if check.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Foreign key check failed")
            if check.execute("PRAGMA integrity_check").fetchall() != [('ok',)]:
                raise ValueError("Staged database failed integrity check")
        safety.touch(exist_ok=False)
        with closing(sqlite3.connect(DB_PATH.absolute().as_uri()+'?mode=ro&immutable=1', uri=True)) as src, closing(sqlite3.connect(safety)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchall() != [('ok',)]:
                raise ValueError("Pre-restore safety database failed integrity check")
        # SQLite backup commits a complete destination image; callers must stop
        # all writers and hold the runtime lock as in app.maintenance.
        if inspect(DB_PATH)[1] != live_before or inspect(source)[1] != original:
            raise ValueError("Database changed before restore")
        with closing(sqlite3.connect(staged)) as src, closing(sqlite3.connect(DB_PATH.absolute().as_uri()+'?mode=rw',uri=True)) as dst:
            src.backup(dst)
    return safety


def git_checkpoint(project_path: Path, message: str) -> str:
    if linked(project_path) or any(linked(p) for p in project_path.rglob("*")):
        raise ValueError("Linked checkpoint path denied")
    if not (project_path / ".git").exists():
        subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "init"], cwd=project_path, check=True, capture_output=True, text=True)
    # Keep identity local to this generated project; do not change the user global Git config.
    subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "config", "user.name", "UDF Local"], cwd=project_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "config", "user.email", "udf@localhost"], cwd=project_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "add", "-A"], cwd=project_path, check=True, capture_output=True, text=True)
    result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "commit", "-m", message], cwd=project_path, capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr or "Git checkpoint failed")
    return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "rev-parse", "--short", "HEAD"], cwd=project_path, check=True, capture_output=True, text=True).stdout.strip()


def make_slug(name: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip().lower()).strip("-_")
    return (value[:150] or "new-project")

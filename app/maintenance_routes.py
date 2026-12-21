"""Owner-only operational routes. Database restore stays offline."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, Project
from .project_routes import row_dict
from .services import BACKUP_DIR, audit, create_backup, git_checkpoint
from .workspace_access import _project_workspace

router = APIRouter()


@router.get("/api/logs")
def logs(limit: int = 100, db: Session = Depends(get_db)):
    limit = max(1, min(limit, 500))
    return [
        row_dict(x)
        for x in db.scalars(
            select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
        ).all()
    ]


@router.post("/api/backups")
def backup(db: Session = Depends(get_db)):
    path = create_backup()
    audit(db, "backup.created", path.name, "Manual database backup")
    return {"filename": path.name, "message": "Backup created"}


@router.get("/api/backups")
def backups():
    return [
        {"filename": p.name, "size": p.stat().st_size}
        for p in sorted(BACKUP_DIR.glob("udf_*.db"), reverse=True)
    ]


@router.post("/api/backups/{filename}/restore")
def restore(filename: str, approved: bool = False, db: Session = Depends(get_db)):
    if not approved:
        raise HTTPException(403, "Human approval required: set approved=true")
    raise HTTPException(
        409,
        "Online restore disabled; stop UDF and use python -m app.maintenance restore FILENAME --confirm-offline",
    )


@router.post("/api/projects/{project_id}/checkpoint")
def checkpoint(project_id: int, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    path = _project_workspace(project)
    try:
        commit = git_checkpoint(path, "UDF checkpoint")
    except Exception as exc:
        raise HTTPException(500, f"Git checkpoint failed: {exc}") from exc
    audit(db, "git.checkpoint", project.slug, commit)
    return {"commit": commit, "project": project.slug}

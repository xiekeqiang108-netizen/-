"""Canonical workspace resolution, shared by review and delivery."""

from pathlib import Path, PurePosixPath

from fastapi import HTTPException

from .db import ROOT
from .models import Project


def guarded_project_path(slug, fresh=False, *, runtime=ROOT):
    from .path_guard import project_path

    try:
        return project_path(runtime, slug, fresh)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


SANDBOX_ROOT = ROOT / "sandbox_runs"
SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
_ALLOWED_PATCH_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
}


def _validate_patch_paths(patch_text: str):
    if len(patch_text.encode("utf-8")) > 100_000:
        raise HTTPException(413, "Patch exceeds 100 KB limit")
    paths = []
    for line in patch_text.splitlines():
        if line.startswith(("+++ ", "--- ")):
            raw = line[4:].split("\t", 1)[0].strip()
            if raw == "/dev/null":
                continue
            if raw.startswith(("a/", "b/")):
                raw = raw[2:]
            path = PurePosixPath(raw)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in raw
                or ":" in raw
                or not path.parts
            ):
                raise HTTPException(400, "Patch contains an unsafe file path")
            if any(
                part in {".git", "__pycache__", ".venv", "venv", "node_modules"}
                for part in path.parts
            ):
                raise HTTPException(400, "Patch targets a protected directory")
            if path.suffix.lower() not in _ALLOWED_PATCH_SUFFIXES:
                raise HTTPException(
                    400,
                    f"Patch file type is not allowed: {path.suffix or '(no extension)'}",
                )
            paths.append(path.as_posix())
    if not paths:
        raise HTTPException(400, "Patch has no recognized file changes")
    if len(set(paths)) > 100:
        raise HTTPException(413, "A proposal may change at most 100 files")
    return sorted(set(paths))


def _project_workspace(project: Project, *, runtime=ROOT) -> Path:
    from sqlalchemy.orm import object_session

    from .import_issues import blocked

    session = object_session(project)
    if session is None:
        from .db import SessionLocal

        with SessionLocal() as check:
            imported = blocked(check, project.id)
    else:
        imported = blocked(session, project.id)
    if project.status == "import_review" or imported:
        raise HTTPException(409, "Imported baseline has no executable workspace")
    # Resolve the canonical project folder and ensure it remains under projects/.
    root = (runtime / "projects").resolve()
    raw = guarded_project_path(project.slug, runtime=runtime)
    if raw.is_symlink() or getattr(raw, "is_junction", lambda: False)():
        raise HTTPException(409, "Linked project workspace denied")
    target = raw.resolve()
    if target.parent != root or not target.exists() or not target.is_dir():
        raise HTTPException(409, "Project workspace is missing or invalid")
    return target


def _latest_staged_workspace(project_id: int, proposal_id: int, *, sandbox=SANDBOX_ROOT) -> Path:
    raw_parent = sandbox / f"project-{project_id}"
    if raw_parent.is_symlink() or getattr(raw_parent, "is_junction", lambda: False)():
        raise HTTPException(409, "Linked staging parent denied")
    parent = raw_parent.resolve()
    if not parent.exists():
        raise HTTPException(409, "No staged workspace exists; stage the proposal first")
    found = list(parent.glob(f"proposal-{proposal_id}-*"))
    if not found:
        raise HTTPException(409, "No staged workspace exists; stage the proposal first")
    # 在跟随链接前拒绝符号链接/联接，避免损坏链接使 stat() 抛出 500。
    if any(
        item.is_symlink() or getattr(item, "is_junction", lambda: False)()
        for item in found
    ):
        raise HTTPException(409, "Linked staging workspace denied")
    candidates = sorted(found, key=lambda x: x.stat().st_mtime, reverse=True)
    workspace = candidates[0].resolve()
    if parent not in workspace.parents or not workspace.is_dir():
        raise HTTPException(400, "Invalid staging workspace")
    if any(
        item.is_symlink() or getattr(item, "is_junction", lambda: False)()
        for item in workspace.rglob("*")
    ):
        raise HTTPException(409, "Staged workspace contains symbolic links")
    return workspace

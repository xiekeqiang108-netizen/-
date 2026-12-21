from app.db import SessionLocal
from app.models import Project
import pytest
from fastapi import HTTPException
from app import main as api
from app.quality import manifest

def link(path,target):
    try: path.symlink_to(target,target_is_directory=True)
    except OSError: pytest.skip('OS does not permit symlinks')

def test_project_alias(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'ROOT',tmp_path)
    root=tmp_path/'projects'; root.mkdir(); (root/'other').mkdir()
    link(root/'alias',root/'other')
    with SessionLocal() as db:
        project = Project(name='alias-guard-check',slug='alias')
        db.add(project)
        db.flush()
        with pytest.raises(HTTPException) as exc:
            api._project_workspace(project)
        assert exc.value.status_code == 409 and 'Linked' in exc.value.detail

def test_stage_parent_alias(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'SANDBOX_ROOT',tmp_path)
    other=tmp_path/'project-2'; other.mkdir(); (other/'proposal-1-a').mkdir()
    link(tmp_path/'project-1',other)
    with pytest.raises(HTTPException): api._latest_staged_workspace(1,1)

def test_stage_alias(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'SANDBOX_ROOT',tmp_path)
    parent=tmp_path/'project-1'; parent.mkdir(); other=parent/'other'; other.mkdir()
    link(parent/'proposal-1-a',other)
    with pytest.raises(HTTPException): api._latest_staged_workspace(1,1)

def test_manifest_ignored_link(tmp_path):
    other=tmp_path/'other'; other.mkdir(); link(tmp_path/'__pycache__',other)
    with pytest.raises(ValueError): manifest(tmp_path)

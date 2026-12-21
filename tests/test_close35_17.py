import ast
import json
from pathlib import Path

import pytest
from test_project_inspection import archive

from app import batch_review, main, project_routes, workflow_actions, workspace_access
from app.delivery import clean
from app.delivery_recovery import clean as recovery_clean
from app.git_workspace import clean as shared_clean

APP = Path(__file__).resolve().parents[1] / "app"


def test_shared_git():
    assert clean is recovery_clean is shared_clean


def test_compatibility_names():
    assert main.create_project is project_routes.create_project
    assert main.decide_change_request is project_routes.decide_change_request
    assert main.workspace_access is workspace_access


def test_valid_overrides(tmp_path, monkeypatch):
    from app.db import SessionLocal
    from app.models import Project
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "SANDBOX_ROOT", tmp_path / "sandbox")
    folder = tmp_path / "projects/demo"
    stage = tmp_path / "sandbox/project-83/proposal-71-approved"
    folder.mkdir(parents=True)
    stage.mkdir(parents=True)
    with SessionLocal() as db:
        project = Project(name="workspace-override-17", slug="demo")
        db.add(project)
        db.flush()
        assert main._project_workspace(project) == folder.resolve()
    assert main._latest_staged_workspace(83,71) == stage.resolve()


def test_bound_workspace_override(monkeypatch):
    monkeypatch.setattr(main, "_project_workspace", lambda _: "current")
    assert workflow_actions.actions().workspace(None) == "current"


def test_unbound_fails_closed(monkeypatch):
    monkeypatch.setattr(workflow_actions, "_actions", None)
    with pytest.raises(RuntimeError):
        workflow_actions.actions()


@pytest.mark.parametrize(
    "part",
    [
        "project_routes",
        "workspace_access",
        "validation_flow",
        "repair_review",
        "autoflow",
        "coordinator",
        "independent_review",
        "repair_flow",
        "default_roles",
    ],
)
def test_no_main_import(part):
    tree = ast.parse((APP / (part + ".py")).read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module not in ("main", "app.main")
            assert not any(a.name in ("main", "app.main") for a in node.names)
        if isinstance(node, ast.Import):
            assert all(a.name != "app.main" for a in node.names)


def test_report_coverage():
    report = batch_review.inspect(
        archive(
            [
                ("a.py", "pass"),
                ("b.ts", 'import "./a";'),
                ("c.sql", "CREATE TABLE demo(id INT PRIMARY KEY);"),
                ("d.py", "def broken("),
                ("e.java", "class E {}"),
                ("f.sql", "ALTER TABLE demo ADD COLUMN f TEXT;"),
                ("data/a.py", "pass"),
            ]
        )
    )
    assert report["coverage"] == {
        "a.py": "imports",
        "b.ts": "imports",
        "c.sql": "sql",
        "d.py": "basic",
        "e.java": "basic",
        "f.sql": "partial",
    }
    assert report["read"] == len(report["coverage"])
    assert "CREATE TABLE demo" not in json.dumps(report)


def test_static_graph_separates_entrypoint():
    files = [("app/" + p.name, p.read_bytes()) for p in APP.glob("*.py")]
    result = batch_review.inspect(archive(files))
    assert not result["graph_partial"]
    assert all(x["code"] != "cycle" for x in result["tasks"])

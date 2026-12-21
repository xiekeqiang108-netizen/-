import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import delivery_recovery as r
from app import serve
from app.bootstrap import initialize
from app.delivery import clean, deliver, git
from app.quality import digest, manifest
from app.runtime_lock import exclusive


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "run"
    folder = root / "projects/demo"
    folder.mkdir(parents=True)
    initialize(folder)
    original = manifest(folder)
    (root / "data").mkdir()
    path = root / "data/udf.db"
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE projects(id INTEGER PRIMARY KEY,slug TEXT,status TEXT);
    INSERT INTO projects VALUES(1,'demo','active'),(2,'another','active');
    CREATE TABLE imported_baselines_r19(project_id INTEGER);
    CREATE TABLE execution_proposals(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id),status TEXT,patch_text TEXT);
    INSERT INTO execution_proposals VALUES(5,1,'approved_for_manual_merge','patch');
    CREATE TABLE audit_logs(id INTEGER PRIMARY KEY,action TEXT,target TEXT,detail TEXT,created_at TEXT);
    """)
    db.close()
    stage = tmp_path / "stage"
    import shutil

    shutil.copytree(folder, stage, ignore=shutil.ignore_patterns(".git"))
    (stage / "app.py").write_bytes(b"print(123)\n")
    (stage / "new.py").write_bytes(b"x=1\n")
    return SimpleNamespace(
        root=root, folder=folder, stage=stage, original=original, path=path
    )


def start(p):
    token = digest([manifest(p.folder), manifest(p.stage), "patch", clean(p.folder)])
    rec = r.start(p.root, 1, 5, digest(manifest(p.stage)), fingerprint=token)
    deliver(p.folder, p.stage, "patch", token, p.root / "journal")
    return rec


@pytest.fixture
def done(project):
    p = project
    p.rec = start(p)
    r.finish(p.root, p.rec, r.view(p.root, p.rec))
    p.token = r.preview(p.root, 1, 5)[1]["approval"]
    return p


def test_rollback_preserves_other_changes(done):
    p = done
    with r.connect(p.path, True) as db:
        db.execute("INSERT INTO execution_proposals VALUES(6,2,'pending','newer work')")
    before = clean(p.folder)
    _old, plan = r.preview(p.root, 1, 5)
    assert plan["restore"] == ["app.py"] and plan["remove_added"] == ["new.py"]
    assert clean(p.folder) == before and len(r.history(p.root, 1)) == 1
    result = r.rollback(p.root, 1, 5, p.token)
    assert result["step"] == "verified" and result["python_checked"] == 2
    assert (
        git(p.folder, "rev-parse", "HEAD^") == before
        and manifest(p.folder) == p.original
    )
    assert len(r.history(p.root, 1)) == 2 and not r.history(p.root, 2)
    with r.connect(p.path) as db:
        assert db.execute(
            "SELECT id,status,patch_text FROM execution_proposals ORDER BY id"
        ).fetchall() == [(5, "rolled_back", "patch"), (6, "pending", "newer work")]
    with pytest.raises(ValueError):
        r.rollback(p.root, 1, 5, p.token)
    subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=p.folder,
        check=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    "case",
    [
        "bundle",
        "database",
        "manifest",
        "dirty",
        "later_commit",
        "wrong_project",
        "wrong_token",
        "imported",
        "patch",
    ],
)
def test_rollback_refusal(done, case):
    p = done
    pid = 1
    token = p.token
    if case in ("bundle", "database", "manifest"):
        filename = {
            "bundle": "code.bundle",
            "database": "database.db",
            "manifest": "checkpoint.json",
        }[case]
        (r.point(p.root, p.rec["id"]) / filename).write_bytes(b"changed")
    elif case in ("dirty", "later_commit"):
        (p.folder / "extra.py").write_bytes(b"x=3")
        if case == "later_commit":
            git(p.folder, "add", ".")
            git(p.folder, "commit", "-m", "later")
    elif case == "wrong_project":
        pid = 2
    elif case == "wrong_token":
        token = "wrong"
    elif case == "imported":
        with r.connect(p.path, True) as db:
            db.execute("INSERT INTO imported_baselines_r19 VALUES(1)")
    else:
        with r.connect(p.path, True) as db:
            db.execute("UPDATE execution_proposals SET patch_text='different'")
    original = manifest(p.folder)
    with pytest.raises(ValueError):
        r.rollback(p.root, pid, 5, token)
    assert original == manifest(p.folder) and not r.marker(p.root).exists()


def test_incomplete_delivery(project, monkeypatch):
    p = project
    start(p)
    monkeypatch.setenv("UDF_RUNTIME_ROOT", str(p.root))
    monkeypatch.setattr(serve, "port_available", lambda: True)
    assert serve.main() == 2
    plan = r.resume(p.root)
    assert plan["step"] == "commit_metadata"
    with pytest.raises(ValueError):
        r.resume(p.root, "bad")
    assert r.resume(p.root, plan["approval"])["step"] == "verified"
    assert len(r.history(p.root, 1)) == 1


def test_cancel_without_mutation(project):
    p = project
    r.start(p.root, 1, 5, digest(manifest(p.stage)))
    v = r.resume(p.root)
    assert v["step"] == "cancel_unapplied"
    r.resume(p.root, v["approval"])
    assert not r.history(p.root, 1) and manifest(p.folder) == p.original


def test_audit_failure_and_resume(done):
    p = done
    with r.connect(p.path, True) as db:
        db.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON audit_logs BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        r.rollback(p.root, 1, 5, p.token)
    with r.connect(p.path, True) as db:
        assert r.identity(db, 1, 5)[1] == "delivered"
        db.execute("DROP TRIGGER stop")
    assert manifest(p.folder) == p.original
    tip = clean(p.folder)
    plan = r.resume(p.root)
    r.resume(p.root, plan["approval"])
    assert clean(p.folder) == tip and len(r.history(p.root, 1)) == 2


def test_after_commit_no_replay(done, monkeypatch):
    p = done
    rename = Path.rename

    def crash(path, dest):
        if path == r.marker(p.root):
            raise OSError("interrupted")
        return rename(path, dest)

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "rename", crash)
        with pytest.raises(OSError):
            r.rollback(p.root, 1, 5, p.token)
    v = r.resume(p.root)
    assert v["step"] == "verified"
    r.resume(p.root, v["approval"])
    assert len(r.history(p.root, 1)) == 2


def test_cli_lock(project, monkeypatch):
    monkeypatch.setenv("UDF_RUNTIME_ROOT", str(project.root))
    monkeypatch.setattr(sys, "argv", ["app.delivery_recovery", "--history", "1"])
    with exclusive(project.root):
        assert r.main() == 2


@pytest.mark.parametrize("exit_code", [0, 1, None])
def test_optional_isolation(done, monkeypatch, exit_code):
    from app import docker_runner as runner

    p = done
    image = "sha256:" + "f" * 64
    with pytest.raises(ValueError):
        r.rollback(p.root, 1, 5, p.token, image)
    with pytest.raises(ValueError):
        r.preview(p.root, 1, 5, "latest")
    token = r.preview(p.root, 1, 5, image)[1]["approval"]

    def fake(command, cwd, timeout):
        assert (
            command[3] == "--pull=never" and image in command and "--network" in command
        )
        assert (
            manifest(cwd) == p.original
            and not (cwd / ".git").exists()
            and cwd != p.folder
        )
        assert "--read-only" in command and timeout == 120
        if exit_code is None:
            raise TimeoutError()
        return SimpleNamespace(returncode=exit_code)

    monkeypatch.setattr(runner, "run_bounded", fake)
    monkeypatch.setattr(runner, "cleanup_test_container", lambda cmd: "simulated")
    result = r.rollback(p.root, 1, 5, token, image)
    assert (
        result["tests"]["state"]
        == {0: "exit_zero", 1: "nonzero", None: "unknown"}[exit_code]
    )
    assert manifest(p.folder) == p.original
    assert len(list(r.base(p.root).glob("*.result.json"))) == 1

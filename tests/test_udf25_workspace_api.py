import io
import zipfile
from local_http import TestClient

from app.main import app
from app.db import DB_PATH
from app.project_import import read_baseline
from app.udf25 import router as workspace_router
from test_import_issue_review import setup, body, approve
from test_v20 import client


def archive(path, content):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(path, content)
    return stream.getvalue()


def task():
    pid, reviews, issue_id = setup()
    assert approve(reviews + "/" + issue_id, body()).status_code == 200
    path = f"/api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}"
    plan = client.get(path + "/preview")
    assert plan.status_code == 200, plan.text
    saved = client.post(path, json={"fingerprint": plan.json()["approval_fingerprint"]})
    assert saved.status_code == 200, saved.text
    return pid, issue_id, path


def isolated_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_router, "WORKSPACE_DB_PATH", tmp_path / "workspace.db")
    monkeypatch.setattr(workspace_router, "_workspace", None)


def test_workspace_preview_save_list_download(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue_id, path = task()
    _, baseline = read_baseline(pid)
    candidate = archive("main.py", "def run():\n    return 'repaired'\n")
    preview = client.post(path + "/workspace/preview", content=candidate,
                          headers={"Content-Type": "application/zip"})
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["diff"] == {"main.py": "changed"}
    assert data["execution_allowed"] is False
    saved = client.post(path + "/workspace", content=candidate,
                        headers={"Content-Type": "application/zip",
                                 "X-UDF-Approval": data["approval"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"] is True and saved.json()["execution_allowed"] is False
    rows = client.get(path + "/workspace")
    assert rows.status_code == 200, rows.text
    assert len(rows.json()["revisions"]) == 1
    revision = rows.json()["revisions"][0]["revision"]
    downloaded = client.get(path + "/workspace/" + revision)
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as z:
        assert z.read("main.py") == b"def run():\n    return 'repaired'\n"
    assert workspace_router.WORKSPACE_DB_PATH != DB_PATH


def test_workspace_rejects_stale_task_after_review_revision(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue_id, path = task()
    candidate = archive("main.py", "def run(): return 3\n")
    preview = client.post(path + "/workspace/preview", content=candidate,
                          headers={"Content-Type": "application/zip"}).json()
    # A second review revision on the original issue invalidates its task binding.
    review_path = f"/api/project-inspection/projects/{pid}/issue-reviews/{issue_id}"
    changed = approve(review_path, {"decision": "dismissed", "rationale": "复核后不再确认"})
    assert changed.status_code == 200, changed.text
    result = client.post(path + "/workspace", content=candidate,
                         headers={"Content-Type": "application/zip",
                                  "X-UDF-Approval": preview["approval"]})
    assert result.status_code == 409


def test_workspace_rejects_unsafe_archive_and_bad_media(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    _, _, path = task()
    bad = archive("../escape.py", "pass\n")
    assert client.post(path + "/workspace/preview", content=bad,
                       headers={"Content-Type": "application/zip"}).status_code == 409
    assert client.post(path + "/workspace/preview", content=bad,
                       headers={"Content-Type": "application/json"}).status_code == 415


def test_workspace_requires_owner_auth(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue_id, path = task()
    unauth = TestClient(app)
    raw = archive("main.py", "pass\n")
    assert unauth.post(path + "/workspace/preview", content=raw,
                       headers={"Content-Type": "application/zip"}).status_code == 401


def test_workspace_requires_current_task_and_approval(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, reviews, issue_id = setup()
    path = f"/api/project-inspection/projects/{pid}/remediation-tasks/{issue_id}"
    raw = archive("main.py", "pass\n")
    assert client.post(path + "/workspace/preview", content=raw,
                       headers={"Content-Type": "application/zip"}).status_code == 409
    assert client.post(path + "/workspace", content=raw,
                       headers={"Content-Type": "application/zip",
                                "X-UDF-Approval": "0" * 64}).status_code == 409


def test_primary_snapshot_and_audit_are_atomic(tmp_path, monkeypatch):
    from sqlalchemy import select, func, event
    from sqlalchemy.orm import Session
    from app.db import SessionLocal
    from app.models import AuditLog
    from app.udf25.primary_workspace import PrimarySnapshot
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    raw = archive('main.py', 'pass # new\n')
    preview = client.post(path+'/workspace/preview', content=raw, headers={'Content-Type':'application/zip'}).json()
    def fail_audit(session, flush_context):
        if any(isinstance(row, PrimarySnapshot) for row in session.new):
            assert session.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid)) == 1
            assert session.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action=='import.workspace_saved_r25', AuditLog.target==str(pid))) == 1
            raise RuntimeError('injected audit failure')
    event.listen(Session, 'after_flush', fail_audit)
    try:
        import pytest
        with pytest.raises(RuntimeError, match='injected audit failure'):
            client.post(path+'/workspace', content=raw, headers={'Content-Type':'application/zip','X-UDF-Approval':preview['approval']})
    finally:
        event.remove(Session, 'after_flush', fail_audit)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid)) == 0
    assert client.post(path+'/workspace', content=raw, headers={'Content-Type':'application/zip','X-UDF-Approval':preview['approval']}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid)) == 1
        assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action=='import.workspace_saved_r25',AuditLog.target==str(pid))) == 1
    assert not workspace_router.WORKSPACE_DB_PATH.exists()


def test_primary_lock_blocks_other_writer_and_stale_snapshot(tmp_path, monkeypatch):
    import sqlite3
    from app.udf25 import primary_workspace as mod
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    raw = archive('main.py','pass # lock\n')
    preview = client.post(path+'/workspace/preview', content=raw, headers={'Content-Type':'application/zip'}).json()
    original = mod.BoundReview.preview
    observed = []
    def probe(self, *args):
        import pytest
        conn = sqlite3.connect(DB_PATH, timeout=0)
        try:
            with pytest.raises(sqlite3.OperationalError, match='locked'):
                conn.execute('BEGIN IMMEDIATE')
            observed.append(True)
        finally:
            conn.close()
        return original(self, *args)
    monkeypatch.setattr(mod.BoundReview, 'preview', probe)
    assert client.post(path+'/workspace', content=raw, headers={'Content-Type':'application/zip','X-UDF-Approval':preview['approval']}).status_code == 200
    assert observed == [True]
    assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}', {'decision':'dismissed','rationale':'复核撤销确认'}).status_code == 200
    assert client.get(path+'/workspace').status_code == 409
    assert client.get(path+'/workspace/'+preview['revision']).status_code == 409
    from app.db import SessionLocal
    from sqlalchemy import select, func
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(mod.PrimarySnapshot).where(mod.PrimarySnapshot.project_id==pid)) == 1


def test_legacy_workspace_is_preserved_and_blocks_upgrade(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    legacy = workspace_router.WORKSPACE_DB_PATH
    legacy.write_bytes(b'legacy test data')
    assert client.get(path+'/workspace').status_code == 409
    assert legacy.read_bytes() == b'legacy test data'


def test_primary_tampered_snapshot_rejects_list_and_download(tmp_path, monkeypatch):
    from app.db import SessionLocal
    from app.udf25.primary_workspace import PrimarySnapshot
    from sqlalchemy import select
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    raw = archive('main.py','pass # integrity\n')
    preview = client.post(path+'/workspace/preview', content=raw, headers={'Content-Type':'application/zip'}).json()
    assert client.post(path+'/workspace', content=raw, headers={'Content-Type':'application/zip','X-UDF-Approval':preview['approval']}).status_code == 200
    with SessionLocal() as db:
        row = db.scalar(select(PrimarySnapshot).where(PrimarySnapshot.project_id==pid))
        row.snapshot = b'corrupt'; db.commit()
    assert client.get(path+'/workspace').status_code == 409
    assert client.get(path+'/workspace/'+preview['revision']).status_code == 409

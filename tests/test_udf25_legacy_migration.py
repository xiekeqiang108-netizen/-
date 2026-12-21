import sqlite3
import pytest
from sqlalchemy import select, func, event
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.models import AuditLog
from app.project_import import read_baseline
from app.import_tasks import list_tasks
from app.udf25.primary_workspace import PrimarySnapshot, BoundReview
from app.udf25.workspace import Workspace
from app.udf25.legacy_migration import migrate
from test_udf25_workspace_api import archive, task, isolated_workspace, client, approve


def legacy(tmp_path, monkeypatch):
    isolated_workspace(tmp_path, monkeypatch)
    pid, issue, path = task()
    _, baseline = read_baseline(pid)
    review = BoundReview(pid, list_tasks(pid)['tasks'], baseline)
    file = tmp_path/'workspace.db'
    ws = Workspace(file, review.resolve, review.authorize)
    raw = archive('main.py','pass # legacy\n')
    preview = ws.preview(str(pid),issue,'owner',baseline,raw)
    ws.save(str(pid),issue,'owner',baseline,raw,preview['approval'])
    return file,pid,issue,path,raw,preview


def count(pid):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(PrimarySnapshot).where(PrimarySnapshot.project_id==pid))


def test_legacy_migrate_preserves_source_backup_and_access(tmp_path,monkeypatch):
    file,pid,issue,path,raw,p=legacy(tmp_path,monkeypatch)
    before=file.read_bytes(); plan=migrate(file)
    assert plan['plan']['insert_count']==1 and not plan['applied'] and count(pid)==0
    assert client.get(path+'/workspace').status_code==409
    backup=tmp_path/'main-backup.db'
    result=migrate(file,plan['approval'],backup)
    assert result['applied'] and file.read_bytes()==before and count(pid)==1
    with sqlite3.connect(backup) as db:
        assert db.execute('PRAGMA quick_check').fetchone()==('ok',)
        assert db.execute('select count(*) from candidate_workspace_r25 where project_id=?',(pid,)).fetchone()==(0,)
    assert migrate(file)['plan']['insert_count']==0
    # Explicit archival after successful verification; no source deletion by migrator.
    file.rename(tmp_path/'workspace-preserved.db')
    assert client.get(path+'/workspace/'+p['revision']).content==raw


def test_legacy_stale_approval_and_corruption_fail_closed(tmp_path,monkeypatch):
    file,pid,issue,path,raw,p=legacy(tmp_path,monkeypatch)
    plan=migrate(file)
    with pytest.raises(ValueError,match='approval stale'):
        migrate(file,'0'*64,tmp_path/'backup.db')
    with sqlite3.connect(file) as db: db.execute('update candidate_workspace set snapshot=?',(b'bad',))
    with pytest.raises(ValueError,match='metadata'):
        migrate(file,plan['approval'],tmp_path/'backup.db')
    assert count(pid)==0 and not (tmp_path/'backup.db').exists()


def test_legacy_historical_binding_preserved_but_not_reenabled(tmp_path,monkeypatch):
    file,pid,issue,path,raw,p=legacy(tmp_path,monkeypatch)
    plan=migrate(file)
    assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'复核撤销确认'}).status_code==200
    with pytest.raises(ValueError,match='approval stale'):
        migrate(file,plan['approval'],tmp_path/'backup.db')
    plan=migrate(file)
    assert plan['plan']['rows'][0]['current'] is False
    migrate(file,plan['approval'],tmp_path/'backup.db')
    file.rename(tmp_path/'preserved.db')
    assert count(pid)==1 and client.get(path+'/workspace').status_code==409


def test_legacy_atomic_rollback_and_existing_backup_not_overwritten(tmp_path,monkeypatch):
    file,pid,issue,path,raw,p=legacy(tmp_path,monkeypatch)
    plan=migrate(file); before=file.read_bytes(); backup=tmp_path/'backup.db'; backup.write_bytes(b'keep')
    with pytest.raises(FileExistsError): migrate(file,plan['approval'],backup)
    assert backup.read_bytes()==b'keep' and count(pid)==0
    def fail(session,ctx,instances):
        if any(isinstance(x,PrimarySnapshot) for x in session.new): raise RuntimeError('injected')
    event.listen(Session,'before_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected'): migrate(file,plan['approval'],tmp_path/'new-backup.db')
    finally: event.remove(Session,'before_flush',fail)
    assert count(pid)==0 and file.read_bytes()==before

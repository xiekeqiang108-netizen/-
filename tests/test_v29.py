import sqlite3
from local_http import TestClient
from app.main import app
from app.diagnostics import inspect_database
from app import services

def test_diagnostics(tmp_path):
    p=tmp_path/'missing.db'
    assert inspect_database(p)['status']=='missing' and not p.exists()
    p.write_bytes(b'not a database')
    assert inspect_database(p)['status']=='failed'
    assert TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="}).get('/api/v29/diagnostics').json()['database']['status']=='ok'

def test_backup_restore(tmp_path, monkeypatch):
    p=tmp_path/'live.db'; b=tmp_path/'backups'; b.mkdir()
    monkeypatch.setattr(services,'DB_PATH',p); monkeypatch.setattr(services,'BACKUP_DIR',b)
    with sqlite3.connect(p) as db: db.execute('create table example (x int)'); db.execute('insert into example values (1)')
    first=services.create_backup(); second=services.create_backup(); assert first!=second
    with sqlite3.connect(p) as db: db.execute('update example set x=2')
    safety=services.restore_backup(first.name)
    with sqlite3.connect(p) as db: assert db.execute('select x from example').fetchone()==(1,)
    with sqlite3.connect(safety) as db: assert db.execute('select x from example').fetchone()==(2,)

def test_online_restore_disabled():
    c=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})
    assert c.post('/api/backups/udf_20260101_000000.db/restore?approved=true').status_code==409

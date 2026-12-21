"""S02: local transport, route-wide credential gate, rotation and offline recovery."""
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from uuid import uuid4

import pytest
from app.main import app
from app import services
from app.db import SessionLocal
from app.members import Member, Membership, hash_token
from app.models import AuditLog
from sqlalchemy import select
from local_http import TestClient
from test_v20 import project_and_profile

TOKEN = 'test-only-token-012345678901234567890'
AUTH = ('owner', TOKEN)
BASE = '/api/v85/admin/members'
READ = '/api/v85/member/projects'


@pytest.mark.parametrize('kwargs', [
    {'client': ('192.0.2.10', 50000)},
    {'client': ('::1', 50000)},
    {'client': None},
    {'base_url': 'http://untrusted.example:8000'},
    {'base_url': 'https://127.0.0.1:8000'},
    {'base_url': 'http://127.0.0.1:8001'},
])
def test_transport_denies_unsupported_scope(kwargs):
    c = TestClient(app, **kwargs)
    assert c.get('/api/health', auth=AUTH).status_code == 403
    assert c.get(READ, headers={'Authorization': 'Bearer '+'a'*43}).status_code == 403


@pytest.mark.parametrize('headers', [
    [('Host','127.0.0.1:8000'),('Host','other.example')],
    [('Origin','http://127.0.0.1:8000'),('Origin','http://evil.example')],
    [('X-Forwarded-For','127.0.0.1')],
    [('Forwarded','for=127.0.0.1')],
    [('X-Forwarded-Host','localhost:8000')],
    [('Sec-Fetch-Site','same-site')],
    [('Origin','http://localhost:8000')],
])
def test_proxy_duplicate_and_cross_origin_denied(headers):
    c = TestClient(app)
    assert c.get('/api/health', auth=AUTH, headers=headers).status_code == 403
    assert c.post(BASE, auth=AUTH, headers=headers, json={}).status_code == 403


def test_duplicate_auth_and_websocket():
    from starlette.websockets import WebSocketDisconnect
    c = TestClient(app)
    r = c.get('/api/health', headers=[('Authorization','Basic abc'),('Authorization','Basic xyz')])
    assert r.status_code == 403
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect('/api/health'):
            pass
    assert e.value.code == 1008


def test_owner_rotation_and_cache(monkeypatch):
    c = TestClient(app)
    assert c.get('/api/health', auth=AUTH).headers['cache-control'] == 'no-store'
    assert c.get('/static/workbench.js', auth=AUTH).headers['cache-control'] == 'no-store'
    assert c.get('/api/health').headers['cache-control'] == 'no-store'
    assert TestClient(app, base_url='http://localhost:8000').get('/api/health', auth=AUTH).status_code == 200
    monkeypatch.setenv('UDF_OWNER_TOKEN', 'new-owner-test-token-012345678901234567890')
    assert c.get('/api/health', auth=AUTH).status_code == 401
    assert c.get('/api/health', auth=('owner','new-owner-test-token-012345678901234567890')).status_code == 200


def test_all_documented_routes_reject_anonymous_and_member():
    c = TestClient(app, follow_redirects=False)
    response = c.post(BASE, auth=AUTH, json={'name': 'audit_'+uuid4().hex})
    assert response.status_code == 200, response.text
    token = response.json()['token']
    paths = c.get('/openapi.json', auth=AUTH).json()['paths']
    n = 0
    for path, methods in paths.items():
        concrete = re.sub(r'\{[^}]+\}', '1', path)
        for method in methods:
            if method not in ('get','post','put','patch','delete','head','options'):
                continue
            n += 1
            assert c.request(method, concrete).status_code == 401, (method,path)
            allowed = method == 'get' and path in (READ,READ+'/{pid}/tasks')
            response = c.request(method, concrete, headers={'Authorization':'Bearer '+token})
            assert response.status_code == (200 if path == READ and allowed else 404 if allowed else 401), (method,path,response.status_code)
    assert n > 250
    # Non-schema routes must also remain owner-only.
    for path in ('/', '/docs', '/redoc', '/openapi.json', '/static/workbench.js'):
        assert c.get(path, headers={'Authorization':'Bearer '+token}).status_code == 401
    print(f'HTTP matrix: {n} documented method/path pairs; anonymous + actual restricted member')


def test_member_rotation_and_fail_closed_roles():
    c = TestClient(app)
    p,_ = project_and_profile()
    member = c.post(BASE, auth=AUTH, json={'name':'rotate_'+uuid4().hex}).json()
    mid, old = member['id'], member['token']
    grant = f'{BASE}/{mid}/projects/{p["id"]}'
    def read(token, path=READ): return c.get(path, headers={'Authorization':'Bearer '+token})
    assert c.put(grant, auth=AUTH, json={'role':'task_reader'}).status_code == 200
    assert read(old).json()[0]['id'] == p['id']
    route = f'{BASE}/{mid}/rotate-token'
    assert c.post(route, headers={'Authorization':'Bearer '+old}).status_code == 401
    r = c.post(route, auth=AUTH)
    assert r.status_code == 200 and r.headers['cache-control'] == 'no-store'
    new = r.json()['token']
    assert new != old and read(old).status_code == 401
    assert read(new).json()[0]['id'] == p['id']
    with SessionLocal() as db:
        assert db.get(Member,mid).token_hash == hash_token(new)
        audit = db.scalar(select(AuditLog).where(AuditLog.action=='member_token_rotate',AuditLog.target==str(mid)))
        assert audit.detail == 'actor=owner' and new not in audit.detail and old not in audit.detail
        db.get(Membership,(mid,p['id'])).role = 'unexpected'; db.commit()
    assert read(new).json() == []
    assert read(new, READ+f'/{p["id"]}/tasks').status_code == 404
    assert c.post(f'{BASE}/{mid}/disable', auth=AUTH).status_code == 200
    assert c.post(route, auth=AUTH).status_code == 404
    assert read(new).status_code == 401


def test_offline_restore_disables_historical_members(tmp_path,monkeypatch):
    live = tmp_path/'live.db'; backups=tmp_path/'backups'; backups.mkdir()
    monkeypatch.setattr(services,'DB_PATH',live); monkeypatch.setattr(services,'BACKUP_DIR',backups)
    with closing(sqlite3.connect(live)) as db, db:
        db.executescript('CREATE TABLE members_v85(id INTEGER PRIMARY KEY, token_hash TEXT, enabled BOOLEAN NOT NULL); CREATE TABLE audit_logs(id INTEGER PRIMARY KEY, action TEXT, target TEXT, detail TEXT, created_at DATETIME); CREATE TABLE business(x INTEGER); INSERT INTO business VALUES(42); INSERT INTO members_v85 VALUES(1,"historical",1),(2,"disabled",0);')
    old = services.create_backup(); before=sha256(old.read_bytes()).hexdigest()
    with closing(sqlite3.connect(live)) as db, db:
        db.execute('UPDATE members_v85 SET enabled=0'); db.execute('UPDATE business SET x=99')
    safety = services.restore_backup(old.name)
    with closing(sqlite3.connect(live)) as db:
        assert db.execute('SELECT id,enabled FROM members_v85 ORDER BY id').fetchall()==[(1,0),(2,0)]
        assert db.execute('SELECT x FROM business').fetchone()==(42,)
        assert db.execute('SELECT action,detail FROM audit_logs').fetchone()==('member_restore_disable_all','actor=offline-owner; disabled=1')
    with closing(sqlite3.connect(safety)) as db:
        assert db.execute('SELECT x FROM business').fetchone()==(99,)
    assert sha256(old.read_bytes()).hexdigest()==before


def test_restore_invalid_member_schema_does_not_touch_live(tmp_path,monkeypatch):
    live=tmp_path/'live.db'; backups=tmp_path/'backups'; backups.mkdir()
    monkeypatch.setattr(services,'DB_PATH',live); monkeypatch.setattr(services,'BACKUP_DIR',backups)
    with closing(sqlite3.connect(live)) as db, db: db.execute('CREATE TABLE business(x INTEGER)')
    old=backups/'udf_20260101_000000.db'
    with closing(sqlite3.connect(old)) as db, db: db.execute('CREATE TABLE members_v85(id INTEGER PRIMARY KEY)')
    before=live.read_bytes()
    with pytest.raises(sqlite3.Error): services.restore_backup(old.name)
    assert live.read_bytes()==before
    assert list(backups.iterdir())==[old]

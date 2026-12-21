from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.members import Member, hash_token
from app.models import Task
from test_v20 import client, project_and_profile
import uuid


def test_member_isolation_and_revocation():
    p,_=project_and_profile(); q,_=project_and_profile()
    with SessionLocal() as db:
        db.add_all([Task(project_id=p['id'],code='A',title='allowed'),Task(project_id=q['id'],code='B',title='private')]); db.commit()
    r=client.post('/api/v85/admin/members',json={'name':'member_'+uuid.uuid4().hex}); assert r.status_code==200,r.text
    data=r.json(); mid=data['id']; token=data['token']
    assert r.headers['cache-control']=='no-store'
    with SessionLocal() as db: assert db.get(Member,mid).token_hash==hash_token(token) != token
    c=TestClient(app,headers={'Authorization':'Bearer '+token})
    base='/api/v85/member/projects'; grant=f'/api/v85/admin/members/{mid}/projects/{p["id"]}'
    assert c.get(base).json()==[]
    assert client.put(grant,json={'role':'viewer'}).status_code==200
    assert [x['id'] for x in c.get(base).json()]==[p['id']]
    assert c.get(f'{base}/{p["id"]}/tasks').status_code==404
    assert client.put(grant,json={'role':'task_reader'}).status_code==200
    assert [x['title'] for x in c.get(f'{base}/{p["id"]}/tasks').json()]==['allowed']
    assert c.get(f'{base}/{q["id"]}/tasks').status_code==404
    for path in ['/api/projects','/docs','/openapi.json','/api/v60/readiness','/static/workbench.html']:
        assert c.get(path).status_code==401
    assert c.put(grant,json={'role':'task_reader'}).status_code==401
    assert c.post(base,json={}).status_code==401
    assert client.delete(grant).status_code==200
    assert c.get(base).json()==[]
    assert client.post(f'/api/v85/admin/members/{mid}/disable').status_code==200
    assert c.get(base).status_code==401


def test_member_anonymous_and_owner_missing(monkeypatch):
    c=TestClient(app)
    assert c.get('/api/v85/member/projects').status_code==401
    assert c.get('/api/v85/member/projects/1/tasks',headers={'Authorization':'Bearer '+'x'*43}).status_code==401
    monkeypatch.delenv('UDF_OWNER_TOKEN')
    assert c.get('/api/v85/member/projects').status_code==503

import asyncio
from uuid import uuid4
from app import main
from app.db import SessionLocal
from app.models import AIProfile
from local_http import TestClient

client = TestClient(main.app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})

def make_project():
    token = uuid4().hex[:8]
    r = client.post('/api/projects', json={'name':f'V15 Project {token}','slug':f'v15-project-{token}','description':'AI planning test'})
    assert r.status_code == 200, r.text
    return r.json()

def make_profile():
    with SessionLocal() as db:
        profile = AIProfile(name=f'mock-{uuid4().hex[:8]}', provider='openai-compatible', base_url='http://127.0.0.1:9999/v1', model='mock-model', api_key_env='UDF_TEST_KEY')
        db.add(profile); db.commit(); db.refresh(profile)
        return profile.id

def test_ai_draft_requires_human_decision(monkeypatch):
    async def fake_call(profile, system_prompt, user_text, project_id):
        assert '项目名称' in user_text
        return '# 需求草案\n\n- 已确认事实与待确认问题'
    monkeypatch.setattr(main, '_call_ai', fake_call)
    project = make_project(); profile_id = make_profile()
    response = client.post(f"/api/projects/{project['id']}/ai/prd", json={
        'profile_id': profile_id, 'input_text': '我想开发一个本地订单管理软件，支持多项目订单录入与查询。'
    })
    assert response.status_code == 200, response.text
    artifact = response.json()
    assert artifact['status'] == 'draft'
    assert artifact['artifact_type'] == 'prd'
    rejected = client.post(f"/api/projects/{project['id']}/artifacts/{artifact['id']}/decision", json={
        'approved': False, 'decision_note': '需要补充数据权限边界', 'approver': 'owner'
    })
    assert rejected.status_code == 200
    assert rejected.json()['status'] == 'rejected'

def test_ai_work_rejects_unknown_work_type():
    project = make_project(); profile_id = make_profile()
    response = client.post(f"/api/projects/{project['id']}/ai/execute-code", json={
        'profile_id': profile_id, 'input_text': '请执行代码并修改生产数据'
    })
    assert response.status_code == 404

def test_artifact_cannot_be_decided_twice(monkeypatch):
    async def fake_call(profile, system_prompt, user_text, project_id): return '澄清问题：用户权限如何划分？'
    monkeypatch.setattr(main, '_call_ai', fake_call)
    project = make_project(); profile_id = make_profile()
    artifact = client.post(f"/api/projects/{project['id']}/ai/clarify", json={
        'profile_id': profile_id, 'input_text': '我要建立一个供团队管理软件项目的系统。'
    }).json()
    path = f"/api/projects/{project['id']}/artifacts/{artifact['id']}/decision"
    assert client.post(path, json={'approved': True, 'approver':'owner'}).status_code == 200
    assert client.post(path, json={'approved': False, 'approver':'owner'}).status_code == 409

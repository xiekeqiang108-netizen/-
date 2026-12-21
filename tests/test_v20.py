from uuid import uuid4
from app import main
from app.db import SessionLocal
from app.models import AIProfile
from local_http import TestClient

client = TestClient(main.app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})

def project_and_profile():
    token = uuid4().hex[:8]
    project = client.post('/api/projects', json={'name':f'V20 Project {token}','slug':f'v20-project-{token}','description':'workflow test'}).json()
    with SessionLocal() as db:
        profile = AIProfile(name=f'v20-{token}', provider='openai-compatible', base_url='http://127.0.0.1:9999/v1', model='mock-v20', api_key_env='UDF_TEST_KEY')
        db.add(profile); db.commit(); db.refresh(profile)
        profile_id = profile.id
    return project, profile_id

def test_v20_workflow_steps_are_sequential_and_manual(monkeypatch):
    async def fake_call(profile, system_prompt, user_text, project_id):
        assert '不得执行工具、命令或文件操作' in system_prompt
        return '角色输出草案'
    monkeypatch.setattr(main, '_call_ai', fake_call)
    project, profile_id = project_and_profile()
    created = client.post(f"/api/projects/{project['id']}/v2/workflows", json={'title':'订单模块开发','input_text':'开发一个订单录入、查询和导出功能的管理系统。'})
    assert created.status_code == 200, created.text
    workflow, steps = created.json()['workflow'], created.json()['steps']
    assert len(steps) == 6
    second = client.post(f"/api/v2/workflows/{workflow['id']}/steps/{steps[1]['id']}/run", json={'profile_id':profile_id})
    assert second.status_code == 409
    first = client.post(f"/api/v2/workflows/{workflow['id']}/steps/{steps[0]['id']}/run", json={'profile_id':profile_id})
    assert first.status_code == 200
    assert first.json()['status'] == 'completed'

def test_v20_proposal_requires_passed_test_before_approval():
    project, _ = project_and_profile()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={'title':'新增 API','summary':'test','patch_text':'diff --git a/x b/x\n+hello'}).json()
    decision_path = f"/api/projects/{project['id']}/v2/proposals/{proposal['id']}/decision"
    assert client.post(decision_path, json={'approved':True,'decision_note':'ok'}).status_code == 409
    bad_test = client.post(f"/api/projects/{project['id']}/v2/test-runs", json={'test_name':'pytest','status':'passed','exit_code':1,'proposal_id':proposal['id']})
    assert bad_test.status_code == 400
    good_test = client.post(f"/api/projects/{project['id']}/v2/test-runs", json={'test_name':'pytest','command':'python -m pytest -q','status':'passed','exit_code':0,'output':'8 passed','proposal_id':proposal['id']})
    assert good_test.status_code == 200
    approved = client.post(decision_path, json={'approved':True,'decision_note':'人工审查通过'})
    assert approved.status_code == 409  # manual evidence is no longer sufficient

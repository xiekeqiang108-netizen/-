from local_http import TestClient
from app.main import app

def test_workbench_v68_contract():
    c=TestClient(app)
    auth=('owner','test-only-token-012345678901234567890')
    js=c.get('/static/workbench.js',auth=auth)
    assert js.status_code==200
    for label in ['研发策略','批准此模型计划','执行独立本地 AI 审查','expected_active','app.deploy --help']:
        assert label in js.text
    paths=c.get('/openapi.json',auth=auth).json()['paths']
    for path in ['/api/v64/projects/{pid}/strategies','/api/v64/projects/{pid}/strategies/{sid}/approve','/api/v64/projects/{pid}/strategies/roles/{role}/activate','/api/v63/workflows/{wid}/preview','/api/v63/workflows/{wid}/authorize','/api/v62/projects/{pid}/proposals/{proposal_id}/review']:
        assert 'post' in paths[path]

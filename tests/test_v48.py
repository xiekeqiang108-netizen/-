from local_http import TestClient
from app.main import app

def test_extended_workbench_assets_and_routes():
    c=TestClient(app)
    auth=('owner','test-only-token-012345678901234567890')
    js=c.get('/static/workbench.js',auth=auth)
    assert js.status_code==200
    for label in ['项目创建','自动研发','模型评测','提炼待审核经验','预览代码变更']:
        assert label in js.text
    schema=c.get('/openapi.json',auth=auth).json()['paths']
    for path,method in [('/api/projects','post'),('/api/v41/workflows/{wid}/authorize','post'),('/api/v41/workflows/{wid}/cancel','post'),('/api/v43/projects/{pid}/workflows/{wid}/validation','post'),('/api/v34/projects/{pid}/workflows/{wid}/proposal-preview','get'),('/api/v45/evaluate/{pid}','post'),('/api/v45/evaluations/{pid}','get'),('/api/v46/projects/{pid}/learning/tests/{tid}/extract','post')]:
        assert method in schema[path]

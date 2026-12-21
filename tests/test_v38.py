from local_http import TestClient
from app.main import app

def test_workbench_assets_protected():
    c=TestClient(app)
    for path in ['/static/workbench.html','/static/workbench.js']:
        assert c.get(path).status_code==401
        r=c.get(path,auth=('owner','test-only-token-012345678901234567890'))
        assert r.status_code==200
        assert 'workbench' in r.text or 'textContent' in r.text

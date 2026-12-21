from local_http import TestClient
from app.main import app
TOKEN = 'test-only-token-012345678901234567890'

def test_owner_boundary(monkeypatch):
    c = TestClient(app)
    for path in ['/', '/docs', '/openapi.json', '/api/projects', '/static/index.html']:
        assert c.get(path).status_code == 401
    assert c.get('/api/health', auth=('owner','wrong')).status_code == 401
    assert c.get('/api/health', auth=('owner',TOKEN)).status_code == 200
    monkeypatch.delenv('UDF_OWNER_TOKEN')
    assert c.get('/api/health', auth=('owner',TOKEN)).status_code == 503

def test_weak_owner_password_requires_explicit_test_flag(monkeypatch):
    c = TestClient(app)
    monkeypatch.setenv('UDF_ALLOW_WEAK_OWNER_PASSWORD', '1')
    monkeypatch.setenv('UDF_OWNER_TOKEN', '123')
    assert c.get('/api/health').status_code == 401
    assert c.get('/api/health', auth=('owner', '123')).status_code == 200
    assert c.get('/api/health', auth=('owner', '1234')).status_code == 401
    monkeypatch.delenv('UDF_ALLOW_WEAK_OWNER_PASSWORD')
    assert c.get('/api/health', auth=('owner', '123')).status_code == 503
    monkeypatch.setenv('UDF_OWNER_TOKEN', TOKEN)
    monkeypatch.setenv('UDF_ALLOW_WEAK_OWNER_PASSWORD', '1')
    assert c.get('/api/health', auth=('owner', '123')).status_code == 401
    assert c.get('/api/health', auth=('owner', TOKEN)).status_code == 200


def test_cross_origin():
    c = TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})
    for origin in ['null','http://evil.example','https://127.0.0.1:8000']:
        assert c.post('/api/projects', headers={'Origin':origin},json={}).status_code == 403
    assert c.post('/api/projects', headers={'Origin':'http://127.0.0.1:8000'},json={}).status_code == 422
    assert c.post('/api/projects', headers={'Sec-Fetch-Site':'cross-site'},json={}).status_code == 403

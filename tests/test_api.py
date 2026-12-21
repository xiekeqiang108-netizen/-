from local_http import TestClient
from app.main import app

client = TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})

def test_health():
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'ok'

def test_create_project_and_requirement():
    response = client.post('/api/projects', json={'name':'Test Project QA','slug':'test-project-qa','description':'test'})
    assert response.status_code in (200, 409)
    if response.status_code == 200:
        project_id = response.json()['id']
        req = client.post(f'/api/projects/{project_id}/requirements', json={'code':'REQ-001','title':'Test requirement'})
        assert req.status_code == 200

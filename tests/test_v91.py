from test_v20 import client, project_and_profile
from app.business_templates import draft, fingerprint


def test_listing_template_draft_and_baseline_gate():
    project, _ = project_and_profile()
    other, _ = project_and_profile()
    pid = project['id']
    path = f'/api/v91/projects/{pid}/business-templates'
    template = client.get(path).json()
    assert template['requires_review'] is True
    assert template['fingerprint'] == fingerprint(draft())
    assert client.post(path+'/listing-us-home-v1', json={'fingerprint':'0'*64}).status_code == 409
    assert client.post(path+'/listing-us-home-v1', json={'fingerprint':template['fingerprint'],'approved':True}).status_code == 422
    response = client.post(path+'/listing-us-home-v1', json={'fingerprint':template['fingerprint']})
    assert response.status_code == 200, response.text
    row = response.json()
    assert row['state'] == 'draft' and row['missing'] == []
    body = {'interview_id':row['id'],'fingerprint':row['fingerprint'],'title':'Listing AI'}
    workflow = f'/api/v40/projects/{pid}/workflows'
    assert client.post(workflow,json=body).status_code == 409
    assert client.get(f"/api/v33/projects/{other['id']}/interviews").json() == []
    assert client.post(f"/api/v40/projects/{other['id']}/workflows",json=body).status_code == 404
    assert client.post(f"/api/v33/projects/{pid}/interviews/{row['id']}/decision",json={'fingerprint':row['fingerprint'],'approved':True}).status_code == 200
    assert client.post(workflow,json=body).status_code == 200


def test_template_missing_project_and_authentication():
    from local_http import TestClient
    from app.main import app
    url = '/api/v91/projects/999999999/business-templates'
    assert client.get(url).status_code == 404
    assert TestClient(app).get(url).status_code == 401

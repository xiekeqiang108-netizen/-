from local_http import TestClient
from app.main import app
from uuid import uuid4

client = TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})

def make_project():
    token = uuid4().hex[:8]
    r = client.post('/api/projects', json={'name':f'V11 Governance {token}','slug':f'v11-governance-{token}','description':'test'})
    assert r.status_code == 200, r.text
    return r.json()

def test_modules_and_task_dependency_cycle_protection():
    p = make_project(); pid = p['id']
    m = client.post(f'/api/projects/{pid}/modules', json={'code':'CORE','name':'Core module'})
    assert m.status_code == 200, m.text
    t1 = client.post(f'/api/projects/{pid}/tasks', json={'code':'TASK-01','title':'First','module_id':m.json()['id']})
    t2 = client.post(f'/api/projects/{pid}/tasks', json={'code':'TASK-02','title':'Second'})
    assert t1.status_code == 200 and t2.status_code == 200
    dep = client.post(f'/api/projects/{pid}/tasks/{t2.json()["id"]}/dependencies', json={'depends_on_task_id':t1.json()['id']})
    assert dep.status_code == 200, dep.text
    cycle = client.post(f'/api/projects/{pid}/tasks/{t1.json()["id"]}/dependencies', json={'depends_on_task_id':t2.json()['id']})
    assert cycle.status_code == 400

def test_change_approval_and_project_settings():
    p = make_project(); pid = p['id']
    c = client.post(f'/api/projects/{pid}/change-requests', json={'code':'CR-001','title':'Add reports','reason':'Business need','impact_analysis':'Touches reports module'})
    assert c.status_code == 200, c.text
    d = client.post(f'/api/projects/{pid}/change-requests/{c.json()["id"]}/decision?approved=true&decision_note=Accepted')
    assert d.status_code == 200 and d.json()['status'] == 'approved'
    setting = client.put(f'/api/projects/{pid}/settings', json={'key':'runtime.profile','value':'local'})
    assert setting.status_code == 200
    assert client.get(f'/api/projects/{pid}/settings').json()['runtime.profile'] == 'local'

def test_template_export_import():
    p = make_project(); pid = p['id']
    client.post(f'/api/projects/{pid}/modules', json={'code':'BASE','name':'Base'})
    exported = client.get(f'/api/projects/{pid}/template-export')
    assert exported.status_code == 200
    imported = client.post('/api/projects/template-import', json=exported.json())
    assert imported.status_code == 200, imported.text
    assert imported.json()['id'] != pid

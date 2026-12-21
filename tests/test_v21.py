from uuid import uuid4
from local_http import TestClient
from app import main

client = TestClient(main.app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})


def make_project():
    token = uuid4().hex[:8]
    response = client.post('/api/projects', json={
        'name': f'V21 Sandbox {token}',
        'slug': f'v21-sandbox-{token}',
        'description': 'staging workspace test'
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_v21_stages_patch_without_modifying_live_project_and_validates():
    project = make_project()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={
        'title': 'Add valid Python module',
        'summary': 'staging test',
        'patch_text': '''diff --git a/hello.py b/hello.py\nnew file mode 100644\nindex 0000000..e69de29\n--- /dev/null\n+++ b/hello.py\n@@ -0,0 +1,2 @@\n+def hello():\n+    return "hello"\n'''
    })
    assert proposal.status_code == 200, proposal.text
    staged = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal.json()['id']}/stage")
    assert staged.status_code == 200, staged.text
    assert staged.json()['live_project_modified'] is False
    assert any(x['path'] == 'hello.py' for x in staged.json()['changed_files'])
    validation = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal.json()['id']}/validate")
    assert validation.status_code == 200, validation.text
    assert validation.json()['test_run']['status'] == 'passed'
    assert validation.json()['execution_performed'] is False
    assert not (main.ROOT / 'projects' / project['slug'] / 'hello.py').exists()


def test_v21_rejects_path_traversal_patch():
    project = make_project()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={
        'title': 'Unsafe path patch',
        'patch_text': '''diff --git a/../escape.py b/../escape.py\n--- a/../escape.py\n+++ b/../escape.py\n@@ -0,0 +1 @@\n+print(1)\n'''
    })
    assert proposal.status_code == 200, proposal.text
    staged = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal.json()['id']}/stage")
    assert staged.status_code == 400


def test_v21_rejects_non_code_file_types():
    project = make_project()
    proposal = client.post(f"/api/projects/{project['id']}/v2/proposals", json={
        'title': 'Disallowed binary patch',
        'patch_text': '''diff --git a/payload.exe b/payload.exe\n--- a/payload.exe\n+++ b/payload.exe\n@@ -0,0 +1 @@\n+bad\n'''
    })
    assert proposal.status_code == 200, proposal.text
    staged = client.post(f"/api/projects/{project['id']}/v2/proposals/{proposal.json()['id']}/stage")
    assert staged.status_code == 400

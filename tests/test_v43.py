"""Business integration with deterministic mock drafts, no external calls."""
import json
from app import main
from test_v20 import client, project_and_profile


import pytest

@pytest.mark.parametrize("exit_code,state", [(1,"test_failed"),(125,"blocked"),(0,"blocked")])
def test_validation_flow(monkeypatch,exit_code,state):
    p, profile = project_and_profile()
    pid = p['id']
    root = main.ROOT / 'projects' / p['slug']
    root.mkdir(parents=True, exist_ok=True)
    source = root / 'listing.py'
    source.write_text('def valid_title(title):\n    return bool(title)\n', encoding='utf-8')
    patch = 'diff --git a/listing.py b/listing.py\n--- a/listing.py\n+++ b/listing.py\n@@ -1,2 +1,2 @@\n def valid_title(title):\n-    return bool(title)\n+    return bool(title.strip()) and len(title) <= 68\n'
    answers = dict(goal='Validate listing titles', users='Owner only', scope='Title validation only; no publishing', data='Synthetic title text', security='Local only', failure='Reject invalid titles', deployment='Python', acceptance='Reject blank or over 68 characters', model_policy='Mock only')
    url = f'/api/v33/projects/{pid}/interviews'
    def post(path, data=None):
        r = client.post(path, json=data) if data is not None else client.post(path)
        assert r.status_code == 200, r.text
        return r.json()
    req = post(url, dict(project_type='ai', brief='Listing title validator', answers=answers))
    post(f"{url}/{req['id']}/decision", dict(fingerprint=req['fingerprint'], approved=True))
    w = post(f'/api/projects/{pid}/v2/workflows', dict(title='Listing validator', input_text=json.dumps(answers)))
    wid = w['workflow']['id']
    post(f'/api/v32/workflows/{wid}/enable')
    drafts = [dict(requirements=['Reject blank or long titles'], questions=[]), dict(modules=['listing.py'], interfaces=['valid_title']), dict(tasks=['Change validator'], acceptance=['68 character limit']), dict(patch=patch), dict(test_plan=['Boundary and blank title']), dict(blockers=[], recommendations=[])]
    for step, draft in zip(w['steps'], drafts):
        async def mock(*args): return json.dumps(dict(summary='Fixture draft', risks=[], **draft))
        monkeypatch.setattr(main, '_call_ai', mock)
        sid = step['id']
        post(f'/api/v2/workflows/{wid}/steps/{sid}/run', dict(profile_id=profile))
        h = client.get(f'/api/v32/workflows/{wid}/handoffs').json()[-1]
        if h['state']=='pending':
            post(f'/api/v32/workflows/{wid}/handoffs/{sid}/decision', dict(fingerprint=h['fingerprint'], approved=True))
    bridge = f'/api/v34/projects/{pid}/workflows/{wid}'
    preview = client.get(bridge+'/proposal-preview')
    assert preview.status_code==200, preview.text
    assert preview.json()['test_evidence'] is False
    def fake_runner(*args):
        return {'test_run': {'status':'passed' if exit_code==0 else 'failed','exit_code':exit_code}}
    monkeypatch.setattr(main,'v22_run_isolated_tests',fake_runner)
    url=f'/api/v43/projects/{pid}/workflows/{wid}/validation'
    assert client.post(url,json={'fingerprint':'wrong'}).status_code==409
    result=post(url,{'fingerprint':preview.json()['fingerprint']})
    assert result['state']==state
    assert client.get(url).json()==result
    assert client.post(url,json={'fingerprint':preview.json()['fingerprint']}).status_code==409
    assert 'len(title)' not in source.read_text()

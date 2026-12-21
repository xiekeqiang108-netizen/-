"""Business integration with deterministic mock drafts, no external calls."""
import json
from app import main
from test_v20 import client, project_and_profile


def test_pipeline_release_chain(monkeypatch, tmp_path):
    p, profile = project_and_profile()
    pid = p['id']
    root = main.ROOT / 'projects' / p['slug']
    root.mkdir(parents=True, exist_ok=True)
    from app.bootstrap import initialize
    from app.delivery import git
    import subprocess, sys, os, zipfile
    from app.release import export, verify
    from app.db import DB_PATH
    from app.version_checkpoint import create, rehearse
    initialize(root)
    source = root / 'listing.py'
    source.write_text('def valid_title(title):\n    return bool(title)\n', encoding='utf-8')
    (root/'tests/test_listing.py').write_text('from listing import valid_title\ndef test_title():\n    assert valid_title("a"*68) and not valid_title("a"*69) and not valid_title("  ")\n', encoding='utf-8')
    git(root,'add','.'); git(root,'commit','-m','Trusted fixture')
    patch = 'diff --git a/listing.py b/listing.py\n--- a/listing.py\n+++ b/listing.py\n@@ -1,2 +1,2 @@\n def valid_title(title):\n-    return bool(title)\n+    return bool(title.strip()) and len(title) <= 68\n'
    answers = dict(goal='Validate listing titles', users='Owner only', scope='Title validation only; no publishing', data='Synthetic title text', security='Local only', failure='Reject invalid titles', deployment='Python', acceptance='Reject blank or over 68 characters', model_policy='Mock only')
    url = f'/api/v33/projects/{pid}/interviews'
    def post(path, data=None):
        r = client.post(path, json=data) if data is not None else client.post(path)
        assert r.status_code == 200, r.text
        return r.json()
    req = post(url, dict(project_type='ai', brief='Listing title validator', answers=answers))
    post(f"{url}/{req['id']}/decision", dict(fingerprint=req['fingerprint'], approved=True))
    started = post(f'/api/v40/projects/{pid}/workflows', dict(title='Listing validator', interview_id=req['id'], fingerprint=req['fingerprint']))
    wid = started['workflow_id']
    w = client.get(f'/api/projects/{pid}/v2/workflows').json()[0]
    assert w['workflow']['id'] == wid
    drafts = [dict(requirements=['Reject blank or long titles'], questions=[]), dict(modules=['listing.py'], interfaces=['valid_title']), dict(tasks=['Change validator'], acceptance=['68 character limit']), dict(patch=patch), dict(test_plan=['Boundary and blank title']), dict(blockers=[], recommendations=[])]
    from app.autoflow import tick as draft_tick
    from app.orchestration import tick as pipeline_tick
    import asyncio
    post(f"/api/v41/workflows/{wid}/authorize",dict(profile_id=profile,approved=True))
    pipeline=f"/api/v71/projects/{pid}/workflows/{wid}/pipeline"
    assert client.post(pipeline,json={}).status_code==403
    post(pipeline,dict(approved=True))
    assert client.post(pipeline,json=dict(approved=True)).status_code==409
    assert not pipeline_tick()
    for step, draft in zip(w['steps'], drafts):
        async def mock(*args): return json.dumps(dict(summary='Fixture draft', risks=[], **draft))
        monkeypatch.setattr(main, '_call_ai', mock)
        sid = step['id']
        assert asyncio.run(draft_tick())
        assert not pipeline_tick()
        h = client.get(f'/api/v32/workflows/{wid}/handoffs').json()[-1]
        if h['state']=='pending':
            post(f'/api/v32/workflows/{wid}/handoffs/{sid}/decision', dict(fingerprint=h['fingerprint'], approved=True))
    bridge = f'/api/v34/projects/{pid}/workflows/{wid}'
    preview = client.get(bridge+'/proposal-preview')
    assert preview.status_code==200, preview.text
    assert preview.json()['test_evidence'] is False
    # Replace ONLY the Docker command in this test with a real local pytest run.
    # The patch and tests are hardcoded trusted fixtures; never use this for AI code.
    monkeypatch.setattr(main, '_docker_test_command', lambda workspace: [sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider'])
    assert asyncio.run(draft_tick()) is False
    assert pipeline_tick()
    assert not pipeline_tick()
    result=client.get(pipeline).json()
    assert result['state']=='awaiting_approval', result
    prop = result['proposal_id']
    base = f'/api/projects/{pid}/v2/proposals/{prop}'
    assert client.get(base+'/quality').json()['eligible']
    assert 'len(title)' not in source.read_text()
    env = dict(os.environ)
    cmd = [sys.executable,'-m','app.delivery',str(pid),str(prop),'--confirm-offline']
    blocked = subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=30)
    assert blocked.returncode != 0 and 'Approved proposal required' in blocked.stderr
    post(base+'/decision',dict(approved=True,decision_note='Synthetic test approval'))
    token = subprocess.check_output(cmd,env=env,text=True,timeout=30).strip().split()[-1]
    assert len(token)==64
    delivered = json.loads(subprocess.check_output(cmd+['--approve',token],env=env,text=True,timeout=30))
    assert delivered['state']=='delivered'
    assert 'len(title)' in source.read_text()
    assert next(x for x in client.get(f'/api/projects/{pid}/v2/proposals').json() if x['id']==prop)['status']=='delivered'
    out=tmp_path/'listing.zip'
    export(root,out,['listing.py','tests/test_listing.py','pytest.ini'])
    assert verify(out)['commit']==delivered['after']
    dest=tmp_path/'standalone'
    with zipfile.ZipFile(out) as z: z.extractall(dest)
    subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider'],cwd=dest,check=True,timeout=30)
    tid=next(t['id'] for t in client.get(f'/api/projects/{pid}/v2/test-runs').json() if t['proposal_id']==prop and t['test_name']=='Docker isolated pytest')
    lesson=post(f'/api/v46/projects/{pid}/learning/tests/{tid}/extract')
    post(f'/api/v35/projects/{pid}/lessons/{lesson["id"]}/approve',dict(fingerprint=lesson['fingerprint']))
    assert lesson['title'] in client.get(f'/api/projects/{pid}/knowledge/context').json()['context']
    checkpoint=tmp_path/'checkpoint'
    create(root,DB_PATH,checkpoint)
    assert rehearse(checkpoint,tmp_path/'recovered')['commit']==delivered['after']

"""Exercise the actual repair orchestration with trusted fixed code, not AI execution."""
import json
import subprocess
import sys
from app import main as api
from app.db import SessionLocal
from app.models import AIProfile
from app.quality import manifest
from app.v20_models import TestRun as RunRecord
from test_v20 import client, project_and_profile


def fixture(monkeypatch):
    p, author = project_and_profile()
    pid = p['id']
    root = api.ROOT / 'projects' / p['slug']
    (root/'listing.py').write_text('def valid(title):\n    return bool(title)\n')
    (root/'test_listing.py').write_text('from listing import valid\ndef test_boundary():\n    assert valid("a"*68) and not valid("a"*69) and not valid(" ")\n')
    def patch(expression):
        return 'diff --git a/listing.py b/listing.py\n--- a/listing.py\n+++ b/listing.py\n@@ -1,2 +1,2 @@\n def valid(title):\n-    return bool(title)\n+    return '+expression+'\n'
    # Only execute hardcoded trusted fixture code on the host. Production uses Docker.
    monkeypatch.setattr(api,'_docker_test_command',lambda workspace:[sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider'])
    base=f'/api/projects/{pid}/v2/proposals'
    r=client.post(base,json=dict(title='Fixture',summary='Trusted fixed example',patch_text=patch('bool(title.strip())')))
    assert r.status_code==200, r.text
    rid=r.json()['id']; url=f'{base}/{rid}'
    assert client.post(url+'/stage').status_code==200
    outcome=client.post(url+'/run-tests').json()['test_run']
    assert outcome['exit_code']==1, outcome
    return pid,author,root,rid,base,patch


def test_real_fixture_repair_review_and_retest(monkeypatch):
    pid,author,root,rid,base,patch=fixture(monkeypatch)
    _,reviewer=project_and_profile()
    with SessionLocal() as db:
        db.get(AIProfile,reviewer).model='independent-v94'; db.commit()
    original=manifest(root)
    async def fix(*args): return json.dumps(dict(analysis='Add title length bound',patch_text=patch('bool(title.strip()) and len(title)<=68')))
    monkeypatch.setattr(api,'_call_ai',fix)
    result=client.post(f'{base}/{rid}/repair',json=dict(approved=True,profile_id=author,max_attempts=1))
    assert result.status_code==200, result.text
    a=result.json()['attempts'][0]; assert a['status']=='passed',a
    cid=a['child_id']; url=f'{base}/{cid}'; human=f'/api/v52/projects/{pid}/proposals/{cid}/review'; ai=f'/api/v62/projects/{pid}/proposals/{cid}/review'
    fp=client.get(human).json()['fingerprint']; approval=dict(approved=True,fingerprint=fp,note='Fixture reviewed')
    assert not client.get(url+'/quality').json()['eligible']
    async def review(*args): return '{"approved":true,"findings":[]}'
    monkeypatch.setattr(api,'_call_ai',review)
    assert client.post(ai,json=dict(approval,profile_id=reviewer)).json()['approved']
    assert client.post(human,json=approval).status_code==200
    assert client.get(url+'/quality').json()['eligible']
    assert client.post(url+'/run-tests').json()['test_run']['exit_code']==0
    assert not client.get(url+'/quality').json()['eligible']
    assert client.post(human,json=approval).status_code==409
    assert manifest(root)==original
    assert not client.get(f'{base}/{rid}/quality').json()['eligible']


def test_stale_failure_during_model_call(monkeypatch):
    pid,author,root,rid,base,patch=fixture(monkeypatch)
    async def fix(*args):
        (root/'listing.py').write_text('def valid(title):\n    return False\n')
        return json.dumps(dict(analysis='Stale fixture',patch_text=patch('bool(title.strip()) and len(title)<=68')))
    monkeypatch.setattr(api,'_call_ai',fix)
    r=client.post(f'{base}/{rid}/repair',json=dict(approved=True,profile_id=author,max_attempts=1))
    assert r.status_code==200,r.text
    a=r.json()['attempts'][0]; assert a['status']=='error' and a['child_id'] is None


def test_new_runner_failure_blocks_old_passing_evidence(monkeypatch):
    pid,author,root,rid,base,patch=fixture(monkeypatch)
    r=client.post(base,json=dict(title='Correct',summary='',patch_text=patch('bool(title.strip()) and len(title)<=68')))
    url=f'{base}/{r.json()["id"]}'
    assert client.post(url+'/stage').status_code==200
    assert client.post(url+'/run-tests').json()['test_run']['exit_code']==0
    assert client.get(url+'/quality').json()['eligible']
    def timeout(*args,**kwargs): raise subprocess.TimeoutExpired(args[0],1,output=b'partial',stderr=b'error')
    monkeypatch.setattr(api,'run_bounded',timeout)
    result=client.post(url+'/run-tests')
    assert result.status_code==200,result.text
    assert result.json()['test_run']['exit_code']==124
    assert not client.get(url+'/quality').json()['eligible']
    assert client.post(url+'/decision',json={'approved':True}).status_code==409

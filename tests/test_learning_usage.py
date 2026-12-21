from app import main
from test_v20 import client, project_and_profile
from app.db import SessionLocal
from app.knowledge import Knowledge


def test_managed_usage_and_revocation(monkeypatch):
    p,profile=project_and_profile(); other,_=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        k=Knowledge(project_id=pid,kind='practice',title='Retry policy',body='Use bounded retry for errors',source='manual',status='approved'); db.add(k); db.commit(); kid=k.id
    calls=[]
    async def fake(profile,system,user,project_id):
        calls.append(user); return 'draft'
    monkeypatch.setattr(main,'_call_ai',fake)
    w=client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'Retry test','input_text':'Implement bounded retry safely'}).json(); wid=w['workflow']['id']; steps=w['steps']
    u=f'/api/v2/workflows/{wid}/steps/'
    assert client.post(u+str(steps[0]['id'])+'/run',json={'profile_id':profile,'include_knowledge':True}).status_code==200
    assert 'Use bounded retry' in calls[0]
    url=f'/api/learning-usage/projects/{pid}/workflows/{wid}'
    r=client.get(url).json(); assert r['attempts'][0]['sources'][0]['id']==kid and r['attempts'][0]['outcome']=='completed' and r['causal_effect']=='undetermined'
    assert client.get(f'/api/learning-usage/projects/{other["id"]}/workflows/{wid}').status_code==404
    with SessionLocal() as db:
        db.get(Knowledge,kid).status='withdrawn'; db.commit()
    assert not client.get(url).json()['attempts'][0]['current']
    assert client.post(u+str(steps[1]['id'])+'/run',json={'profile_id':profile}).status_code==409
    assert len(calls)==1


def test_candidates_scoped(monkeypatch):
    p,_=project_and_profile(); other,_=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        ids=[]
        for scope,status in [(pid,'draft'),(pid,'approved'),(other['id'],'approved'),(pid,'withdrawn')]:
            k=Knowledge(project_id=scope,kind='practice',title='Python retry',body='Use bounded retry',source='manual',status=status); db.add(k); db.flush(); ids.append(k.id)
        db.commit()
    r=client.get(f'/api/learning-usage/projects/{pid}/candidates/{ids[0]}').json()
    assert ids[1] in [x['id'] for x in r['candidates']]
    assert not set(ids[2:]) & {x['id'] for x in r['candidates']}


def test_usage_real_runner_evidence_and_delivery_gate(monkeypatch):
    import sys
    from app.v20_models import TestRun, ExecutionProposal
    p,profile=project_and_profile(); pid=p['id']; root=main.ROOT/'projects'/p['slug']
    with SessionLocal() as db:
        k=Knowledge(project_id=pid,kind='practice',title='Title bounds',body='Check the exact title length boundary',source='manual',status='approved'); db.add(k); db.commit(); kid=k.id
    async def fake(*args): return 'draft'
    monkeypatch.setattr(main,'_call_ai',fake)
    w=client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'Title validation','input_text':'Check title boundaries'}).json(); wid=w['workflow']['id']
    assert client.post(f'/api/v2/workflows/{wid}/steps/{w["steps"][0]["id"]}/run',json={'profile_id':profile,'include_knowledge':True}).status_code==200
    (root/'listing.py').write_text('def valid(title):\n    return bool(title)\n')
    (root/'test_listing.py').write_text('from listing import valid\ndef test_boundary():\n    assert valid("a"*68) and not valid("a"*69) and not valid(" ")\n')
    patch='diff --git a/listing.py b/listing.py\n--- a/listing.py\n+++ b/listing.py\n@@ -1,2 +1,2 @@\n def valid(title):\n-    return bool(title)\n+    return bool(title.strip()) and len(title)<=68\n'
    # Execute only the fixed trusted fixture on the host; no actual Docker or model.
    monkeypatch.setattr(main,'_docker_test_command',lambda workspace:[sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider'])
    base=f'/api/projects/{pid}/v2/proposals'
    r=client.post(base,json={'workflow_id':wid,'title':'Boundary fix','patch_text':patch}); assert r.status_code==200,r.text
    rid=r.json()['id']; url=f'{base}/{rid}'
    assert client.post(url+'/stage').status_code==200
    result=client.post(url+'/run-tests'); assert result.status_code==200,result.text
    t=result.json()['test_run']; assert t['exit_code']==0,t
    report=f'/api/learning-usage/projects/{pid}/workflows/{wid}'
    data=client.get(report).json(); assert data['causal_effect']=='undetermined'
    assert any(x['test_id']==t['id'] and x['evidence_level']=='runner_pass' for x in data['workflow_tests']),data
    assert client.get(url+'/quality').json()['eligible']
    # An unrelated proposal cannot be counted as evidence of this workflow.
    with SessionLocal() as db:
        other=ExecutionProposal(project_id=pid,title='Unrelated',patch_text='x'); db.add(other); db.flush()
        bogus=TestRun(project_id=pid,workflow_id=wid,proposal_id=other.id,test_name='Unrelated',status='passed',exit_code=0); db.add(bogus); db.commit(); bogus_id=bogus.id
    assert bogus_id not in [x['test_id'] for x in client.get(report).json()['workflow_tests']]
    with SessionLocal() as db:
        db.get(Knowledge,kid).status='withdrawn'; db.commit()
    quality=client.get(url+'/quality').json(); assert not quality['eligible'] and 'Knowledge provenance invalid or unresolved' in quality['reasons']
    assert client.post(url+'/decision',json={'approved':True}).status_code==409
    assert (root/'listing.py').read_text()=='def valid(title):\n    return bool(title)\n'

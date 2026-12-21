"""R08B real API/SQLite, fake model and Docker only."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25 import remediation_control as control, isolated_runner as runner, local_repair_model as lm
from test_udf25_r06d import setup_chain, draft, preview as iter_preview, save
from test_udf25_workspace_api import archive
from test_udf25_authorization import client, preview, decide
from test_udf25_r05 import pre,take
from test_udf25_r07 import enabled,clean_test_records
from test_udf25_r06c import run
from test_udf25_r06e import response_from_message


def toggle(path, action, **overrides):
    url=path+'/control';x=client.get(url);assert x.status_code==200,x.text
    return client.post(url,json=dict(action=action,fingerprint=x.json()['approval'],confirmed=True)|overrides)


def test_pause_resume_invalidates_old_workspace_and_iteration(tmp_path,monkeypatch):
    _,_,path,route,root=setup_chain(tmp_path,monkeypatch)
    d=draft(route,root,2);q=iter_preview(route,d)
    raw=archive('main.py','def run(): return 99\n');headers={'Content-Type':'application/zip'}
    p=client.post(path+'/workspace/preview',content=raw,headers=headers).json()
    assert toggle(path,'pause').json()['paused']
    assert client.get(path+'/workspace/'+root).status_code==200
    assert save(route,d,q).status_code==409
    assert client.post(path+'/workspace',content=raw,headers={**headers,'X-UDF-Approval':p['approval']}).status_code==409
    assert toggle(path,'resume').json()['epoch']==2
    assert save(route,d,q).status_code==409
    assert client.post(path+'/workspace',content=raw,headers={**headers,'X-UDF-Approval':p['approval']}).status_code==409
    new=draft(route,root,2);assert save(route,new,iter_preview(route,new)).status_code==200
    p2=client.post(path+'/workspace/preview',content=raw,headers=headers).json()
    assert client.post(path+'/workspace',content=raw,headers={**headers,'X-UDF-Approval':p2['approval']}).status_code==409


def test_pause_invalidates_claim_and_new_grant(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root=setup_chain(tmp_path,monkeypatch)
    ap=path+'/workspace-authorization';p=preview(ap,root);assert decide(ap,p).status_code==200
    q=pre(ap,p).json();receipt=take(ap,p,q).json()
    assert toggle(path,'pause').status_code==200
    with pytest.raises(HTTPException): runner.reserve(pid,issue,p['id'],receipt['fingerprint'])
    assert client.post(ap+'/preview',json={'revision':root,'ttl_seconds':300}).status_code==409
    assert toggle(path,'resume').status_code==200
    with pytest.raises(HTTPException): runner.reserve(pid,issue,p['id'],receipt['fingerprint'])
    assert client.get(ap).json()['intents'][0]['state']=='stale'
    p2=preview(ap,root);assert decide(ap,p2).status_code==200


def test_unresolved_run_blocks_resume(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root=setup_chain(tmp_path,monkeypatch)
    ap=path+'/workspace-authorization';p=preview(ap,root);assert decide(ap,p).status_code==200
    receipt=take(ap,p,pre(ap,p).json()).json();runner.reserve(pid,issue,p['id'],receipt['fingerprint'])
    assert toggle(path,'pause').status_code==200
    assert toggle(path,'resume').status_code==409
    assert client.get(path+'/control').json()['paused']
    assert decide(ap,p,'revoke').status_code==200
    assert toggle(path,'resume').status_code==409


def test_pause_during_model_discards_and_old_plan_stale(tmp_path,monkeypatch):
    _,_,path,_,root=setup_chain(tmp_path,monkeypatch)
    monkeypatch.setenv('UDF_R06C_ENABLE','1');monkeypatch.setenv('UDF_R06C_LOCAL_MODEL','test-local:7b')
    monkeypatch.setattr(lm,'MAX_DAILY',100)
    mp=path+'/repair-model';body={'parent_revision':root,'paths':['main.py']}
    p=client.post(mp+'/preview',json=body).json();old=client.post(mp+'/preview',json=body).json()
    async def pause(cfg,msg):
        assert toggle(path,'pause').status_code==200
        assert toggle(path,'resume').status_code==409
        return response_from_message(msg,2)
    monkeypatch.setattr(lm,'request_model',pause)
    r=run(mp,p);assert r.status_code==200,r.text
    assert r.json()['receipt']['state']=='stale' and r.json()['draft'] is None
    assert toggle(path,'resume').status_code==200
    assert run(mp,old).status_code==409


def test_concurrent_transition_auth_and_tamper(tmp_path,monkeypatch):
    pid,issue,path,_,_=setup_chain(tmp_path,monkeypatch);url=path+'/control'
    a=client.get(url).json();body={'action':'pause','fingerprint':a['approval'],'confirmed':True}
    assert TestClient(app).post(url,json=body).status_code==401
    assert client.post(url,json={**body,'confirmed':False}).status_code==409
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda _:client.post(url,json=body).status_code,range(2)))==[200,409]
    with SessionLocal() as db:
        db.delete(db.get(control.Control,(pid,issue)));db.commit()
    assert client.get(url).status_code==409
    assert client.post(path+'/repair-draft/context',json={'paths':['main.py']}).status_code==409


def test_quality_is_not_acceptance_even_zero(tmp_path,monkeypatch,enabled):
    pid,issue,path,_,root=setup_chain(tmp_path,monkeypatch)
    url=path+'/control/quality';q=client.get(url).json()
    assert q['head']==root and 'no_current_test_evidence' in q['blockers']
    ap=path+'/workspace-authorization';p=preview(ap,root);assert decide(ap,p).status_code==200
    receipt=take(ap,p,pre(ap,p).json()).json();runner.run(pid,issue,p['id'],receipt['fingerprint'])
    q=client.get(url).json();assert q['latest_diagnosis']['state']=='exit_zero_unverified'
    assert not q['acceptance_allowed'] and 'independent_acceptance_not_available' in q['blockers']
    assert toggle(path,'pause').status_code==200
    q=client.get(url).json();assert 'paused' in q['blockers'] and 'no_current_test_evidence' in q['blockers']


def test_quality_flags_removed_baseline_tests(tmp_path,monkeypatch):
    from uuid import uuid4
    from test_project_import import upload,archive as multi,BASE
    from test_udf25_workspace_api import isolated_workspace
    from test_import_issue_review import approve,body
    isolated_workspace(tmp_path,monkeypatch)
    slug='quality-'+uuid4().hex[:10]
    raw=multi([('main.py','def todo():\n    pass\n# TODO: fix\n'),('tests/test_main.py','def test_existing():\n    assert True\n')])
    p=upload('import-preview',raw,slug).json();assert 'tests/test_main.py' in p['plan']['selected_sha256']
    pid=upload('register',raw,slug,p['approval_fingerprint']).json()['project_id'];base=BASE+f'projects/{pid}'
    q=client.get(base+'/issues-preview').json();assert client.post(base+'/issues',json={'fingerprint':q['approval_fingerprint']}).status_code==200
    issue=q['plan']['issues'][0]['issue_id'];assert approve(base+'/issue-reviews/'+issue,body()).status_code==200
    path=base+'/remediation-tasks/'+issue;p=client.get(path+'/preview').json();assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    raw=archive('main.py','def todo(): return 1\n');h={'Content-Type':'application/zip'}
    p=client.post(path+'/workspace/preview',content=raw,headers=h).json()
    assert client.post(path+'/workspace',content=raw,headers={**h,'X-UDF-Approval':p['approval']}).status_code==200
    q=client.get(path+'/control/quality').json();assert q['test_file_changes']=={'tests/test_main.py':'deleted'}
    assert 'test_or_test_config_changed_requires_review' in q['blockers'] and not q['acceptance_allowed']


def test_control_cross_task_and_transaction_rollback(tmp_path,monkeypatch):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    _,_,path,_,_=setup_chain(tmp_path,monkeypatch);_,_,other,_,_=setup_chain(tmp_path,monkeypatch)
    p=client.get(path+'/control').json()
    assert client.post(other+'/control',json=dict(action='pause',fingerprint=p['approval'],confirmed=True)).status_code==409
    def fail(session,ctx):
        if any(isinstance(row,control.Control) for row in session.new): raise RuntimeError('injected control failure')
    event.listen(Session,'after_flush',fail)
    try:
        with pytest.raises(RuntimeError,match='injected control failure'): toggle(path,'pause')
    finally: event.remove(Session,'after_flush',fail)
    assert client.get(path+'/control').json()['epoch']==0
    assert toggle(path,'pause').status_code==200
    assert not client.get(other+'/control').json()['paused']

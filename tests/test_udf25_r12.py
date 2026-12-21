"""State projection, not autonomous scheduling. Test models and Docker only."""
import subprocess
import pytest
from local_http import TestClient
from sqlalchemy import delete, select
from app.main import app
from app.db import SessionLocal
from app.models import AuditLog
from app.udf25 import cumulative_test as ct, revision_merge as rm, new_project_model as nm
from app.interview import Interview
from test_v20 import client
from test_udf25_r10d import new_project
from test_udf25_r10e import setup, draft, save
from test_udf25_r11b import freeze, complete
from test_udf25_r11 import enabled as model_enabled
from test_udf25_r11c import proposal
from test_udf25_r11d import fixture, repair, merge, request
from test_udf25_r11e import project, approved, preview, decision, FakeDocker, enabled as docker_enabled, isolated_test_history
from test_udf25_r08b import toggle


def flow(pid):
    r=client.get(f'/api/v91/projects/{pid}/development-flow');assert r.status_code==200,r.text
    x=r.json();assert x['advisory_only'] and not any(x[k] for k in ('automatic_dispatch','execution_allowed','acceptance_allowed','delivery_allowed','production_ready','closed','independent_business_verified'))
    return x


def test_initial_requirement_and_auth():
    p=new_project();assert flow(p)['next_step']=='create_requirement'
    assert TestClient(app).get(f'/api/v91/projects/{p}/development-flow').status_code==401
    assert client.get('/api/v91/projects/99999999/development-flow').status_code==404
    r=client.post(f'/api/v33/projects/{p}/interviews',json={'brief':'test requirement'});assert r.status_code==200,r.text
    assert flow(p)['next_step']=='complete_requirement'
    assert flow(p)['state_fingerprint']==flow(p)['state_fingerprint']


def test_modular_resume_and_handoff(monkeypatch,model_enabled):
    p,i,url=setup();assert flow(p)['next_step']=='plan_architecture'
    freeze(url);s=flow(p);assert s['next_step']=='generate_module' and s['ready_modules']==['core']
    complete(url,'core',monkeypatch);s=flow(p);assert s['modules_complete']==1 and s['ready_modules']==['entry']
    complete(url,'entry',monkeypatch);assert flow(p)['next_step']=='assemble_candidate'
    save(url,client.get(url+'/modules/assemble').json()['draft']);assert flow(p)['next_step']=='handoff'
    h=client.post(url+'/integration/handoff/confirm',json=proposal(url));assert h.status_code==200,h.text
    target=h.json()['handoff']['imported_project_id'];assert flow(p)['next_step']=='register_issues' and flow(p)['imported_project_id']==target
    assert flow(target)['next_step']=='import_review' and flow(target)['source_project_id']==p
    base=f'/api/project-inspection/projects/{target}'
    pr=client.get(base+'/issues-preview').json();assert client.post(base+'/issues',json={'fingerprint':pr['approval_fingerprint']}).status_code==200
    assert flow(p)['next_step'] in ('review_issues','preview_test')


def test_model_disabled_manual_path():
    p,i,url=setup();assert flow(p)['next_step']=='model_unavailable'
    save(url,draft(url));assert flow(p)['next_step']=='handoff'


def test_pause_repair_and_merge():
    p,i,url,orig,issues,routes=fixture();s=flow(p);assert s['next_step'] in ('repair_candidate','review_issues'),s
    assert all(t['step']=='repair_candidate' for t in s['tasks'])
    assert toggle(routes['main.py'],'pause').status_code==200
    assert flow(p)['next_step']=='paused'
    assert toggle(routes['main.py'],'resume').status_code==200
    a=repair(routes['main.py'],'main.py','print(2)\n');s=flow(p);assert next(t for t in s['tasks'] if t['issue']==issues['main.py'])['step']=='merge_repair'
    v=merge(url,request(issues['main.py'],orig,a));s=flow(p);assert s['head']==v and s['revision_count']==1
    assert next(t for t in s['tasks'] if t['issue']==issues['main.py'])['step']=='merged'
    repair(routes['main.py'],'main.py','print(3)\n',parent=a,register=False);s=flow(p)
    assert next(t for t in s['tasks'] if t['issue']==issues['main.py'])['step']=='record_static'


def test_test_grants_and_zero_never_acceptance(docker_enabled):
    p,i,url,v,_,_=project();s=flow(p);assert s['next_step']=='preview_test',s
    pr=preview(url,v);assert flow(p)['next_step']=='approve_test'
    a=decision(url,pr);assert a.status_code==200
    assert flow(p)['next_step']=='run_local_test'
    ct.run(p,i,pr['id'],a.json()['fingerprint']);s=flow(p)
    assert s['next_step']=='independent_business_required' and not s['root_cause_verified']


def test_failure_triage_no_auto_dispatch(docker_enabled,monkeypatch):
    p,i,url,v,_,_=project();pr=approved(url,v)
    monkeypatch.setattr(FakeDocker,'execute',lambda *args:subprocess.CompletedProcess([],1,'E ImportError private text',''))
    ct.run(p,i,pr['id'],pr['fingerprint']);s=flow(p)
    assert s['next_step']=='diagnose_failure' and s['diagnostic_signals']==['import_signal'] and not s['root_cause_verified']
    assert 'private text' not in str(s)


def test_grant_conflict_and_unresolved(docker_enabled):
    p,i,url,v,_,_=project();a=approved(url,v);b=approved(url,v)
    assert flow(p)['next_step']=='review_test_grants'
    ct.reserve(p,i,a['id'],a['fingerprint']);assert flow(p)['next_step']=='unresolved_execution'


def test_history_tamper_blocks():
    p,i,url,v,_,_=project()
    with SessionLocal() as db:
        db.get(rm.Revision,(p,i,1)).snapshot=b'bad';db.commit()
    assert flow(p)['next_step']=='integrity_blocked'


def test_deleted_ledger_and_no_mutation():
    from app.import_issues import ImportIssueLedger
    p,i,url,v,_,_=project();s=flow(p);target=s['imported_project_id']
    with SessionLocal() as db:
        before=len(db.scalars(select(AuditLog.id)).all())
    assert flow(p)==s
    with SessionLocal() as db:
        assert len(db.scalars(select(AuditLog.id)).all())==before
        db.delete(db.get(ImportIssueLedger,target));db.commit()
    assert flow(p)['next_step']=='integrity_blocked'


def prepare(p,s=None,**extra):
    s=s or flow(p)
    return client.post(f'/api/v91/projects/{p}/development-flow/prepare',json={'state_fingerprint':s['state_fingerprint'],**extra})


def test_prepare_architecture_recovery_stale_and_original_approval(model_enabled,monkeypatch):
    from test_udf25_r11b import plan
    from test_udf25_r11 import envelope
    p,i,url=setup();s=flow(p);calls=[]
    async def fake(cfg,msg):
        calls.append(msg)
        return envelope({'context_fingerprint':v['plan']['context_fingerprint'],'modules':plan()['modules']})
    monkeypatch.setattr(nm.lm,'request_model',fake)
    r=prepare(p,s);assert r.status_code==200,r.text
    data=r.json();v=data['preview'];assert data['action']=='run_architecture' and not data['reused'] and not calls
    assert prepare(p,s).status_code==409
    r=prepare(p);assert r.status_code==200,r.text;assert r.json()['reused'] and r.json()['preview']==v and not calls
    r=client.post(url+'/modules/architecture/'+v['id']+'/run',json={'fingerprint':v['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    assert len(calls)==1 and flow(p)['next_step']=='review_architecture'
    r=prepare(p);assert r.status_code==200,r.text;d=r.json();assert d['action']=='freeze_architecture'
    assert client.post(url+'/modules/plan/freeze',json={**d['input'],'fingerprint':d['preview']['fingerprint'],'confirmed':True}).status_code==200
    assert flow(p)['ready_modules']==['core']


def test_prepare_module_and_assemble_without_auto_save(model_enabled,monkeypatch):
    from test_udf25_r11b import answer, run
    p,i,url=setup();freeze(url)
    assert prepare(p,module_id='entry').status_code==409
    for mid in ['core','entry']:
        r=prepare(p,module_id=mid);assert r.status_code==200,r.text;d=r.json();v=d['preview'];assert d['action']=='run_module'
        async def fake(cfg,msg): return answer(v)
        monkeypatch.setattr(nm.lm,'request_model',fake);assert run(url,v).status_code==200
    r=prepare(p);assert r.status_code==200,r.text;d=r.json();assert d['action']=='save_candidate'
    assert not client.get(url).json()['saved']
    assert client.post(url+'/save',json={**d['input'],'approval':d['preview']['approval'],'confirmed':True}).status_code==200
    assert flow(p)['next_step']=='handoff'


def test_prepare_merge_and_test_requires_original_approval(docker_enabled):
    p,i,url,orig,issues,routes=fixture()
    # Finish both candidates, then use the original approval routes after preparation.
    for file,content in [('main.py','print(2)\n'),('core.py','def f(): return 3\n')]: repair(routes[file],file,content)
    for _ in range(2):
        r=prepare(p);assert r.status_code==200,r.text;d=r.json();assert d['action']=='confirm_merge'
        assert not d['preview']['saved']
        r=client.post(url+'/revisions/confirm',json={**d['input'],'fingerprint':d['preview']['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    s=flow(p);assert s['next_step']=='preview_test'
    assert prepare(p,s).status_code==422
    r=prepare(p,s,image_id='sha256:'+'a'*64);assert r.status_code==200,r.text;d=r.json();v=d['preview'];assert v['state']=='preview'
    assert prepare(p,s,image_id='sha256:'+'a'*64).status_code==409
    r=prepare(p);assert r.status_code==200,r.text;assert r.json()['reused'] and r.json()['preview']['id']==v['id']
    assert decision(url,v).status_code==200 and flow(p)['next_step']=='run_local_test'
    assert prepare(p).status_code==409  # no HTTP execution path


def test_prepare_cross_project_and_forbidden_inputs():
    a,_,_=setup();b,_,_=setup();s=flow(a)
    assert prepare(b,s).status_code==409
    r=client.post(f'/api/v91/projects/{a}/development-flow/prepare',json={'state_fingerprint':s['state_fingerprint'],'confirmed':True});assert r.status_code==422
    assert TestClient(app).post(f'/api/v91/projects/{a}/development-flow/prepare',json={'state_fingerprint':s['state_fingerprint']}).status_code==401


def test_stale_test_after_new_revision(docker_enabled):
    p,i,url,v,routes,a=project();pr=approved(url,v);ct.run(p,i,pr['id'],pr['fingerprint'])
    assert flow(p)['next_step']=='independent_business_required'
    r=repair(routes['main.py'],'main.py','print(6)\n',parent=a);s=flow(p);assert s['next_step']=='merge_repair'
    d=prepare(p).json();res=client.post(url+'/revisions/confirm',json={**d['input'],'fingerprint':d['preview']['fingerprint'],'confirmed':True});assert res.status_code==200,res.text
    s=flow(p);assert s['next_step']=='preview_test' and s['stale_test_count']==1 and s['current_tests']==[]

import io,zipfile
from fastapi import HTTPException
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25.primary_workspace import PrimarySnapshot
from app.udf25 import guided_progress
from test_udf25_r06d import setup_chain,draft,preview,save
from test_udf25_r08b import toggle
from test_udf25_r08d import freeze,evidence,cases
from test_udf25_r08e import submit,SPEC,RESULT
from test_udf25_workspace_api import task,isolated_workspace,archive
from test_import_issue_review import approve
from test_udf25_authorization import client

def get(path, suffix=''):
    r=client.get(path+'/guided-progress'+suffix);assert r.status_code==200,r.text;return r.json()

def test_progress_from_original_to_review_only(tmp_path,monkeypatch):
    _,_,p,route,root=setup_chain(tmp_path,monkeypatch)
    assert get(p)['next_step']=='freeze_plan'
    a=p+'/independent-acceptance';b=p+'/business-acceptance'
    freeze(a);assert get(p)['next_step']=='record_static'
    evidence(a);assert get(p)['next_step']=='freeze_business_spec'
    submit(b,'spec',SPEC);assert get(p)['next_step']=='record_external_results'
    submit(b,'attest',RESULT);x=get(p);assert x['next_step']=='review_only' and x['review_only_preconditions']
    assert not x['production_ready'] and not x['delivery_allowed'] and not x['execution_allowed'] and not x['independent_business_verified']
    d=draft(route,root,2);q=preview(route,d);assert save(route,d,q).status_code==200
    x=get(p);assert x['head']==q['revision'] and x['next_step']=='record_static' and x['current_external_declarations']==0

def test_metadata_selection_is_scoped_and_current(tmp_path,monkeypatch):
    _,_,p,route,root=setup_chain(tmp_path,monkeypatch)
    a=get(p,'/files');b=get(p,'/files?parent_revision='+root)
    assert [f['path'] for f in a['files']]==['main.py'];assert [f['path'] for f in b['files']]==['main.py','other.py']
    assert all(set(f)=={'path','size_bytes','sha256','selectable','reason'} for f in b['files']) and b['metadata_only']
    assert b['files'][0]['sha256']!=a['files'][0]['sha256']
    d=draft(route,root,2);q=preview(route,d);assert save(route,d,q).status_code==200
    assert client.get(p+'/guided-progress/files?parent_revision='+root).status_code==409
    assert get(p,'/files?parent_revision='+q['revision'])['parent_revision']==q['revision']
    assert TestClient(app).get(p+'/guided-progress/files').status_code==401
    assert TestClient(app).get(p+'/guided-progress').status_code==401
    _,_,other,_,_=setup_chain(tmp_path,monkeypatch)
    assert client.get(other+'/guided-progress/files?parent_revision='+q['revision']).status_code==409

def test_paused_and_revoked_task(tmp_path,monkeypatch):
    pid,issue,p,_,root=setup_chain(tmp_path,monkeypatch)
    assert toggle(p,'pause').status_code==200;assert get(p)['next_step']=='paused'
    assert all(not f['selectable'] for f in get(p,'/files?parent_revision='+root)['files'])
    assert toggle(p,'resume').status_code==200;assert get(p)['epoch']==2
    assert approve(f'/api/project-inspection/projects/{pid}/issue-reviews/{issue}',{'decision':'dismissed','rationale':'重新复核不确认'}).status_code==200
    assert client.get(p+'/guided-progress').status_code==409 and client.get(p+'/guided-progress/files').status_code==409

def add(p,raw):
    h={'Content-Type':'application/zip'};r=client.post(p+'/workspace/preview',content=raw,headers=h);assert r.status_code==200,r.text
    r=client.post(p+'/workspace',content=raw,headers={**h,'X-UDF-Approval':r.json()['approval']});assert r.status_code==200,r.text
    return r.json()['revision']

def test_no_candidate_and_ambiguity(tmp_path,monkeypatch):
    isolated_workspace(tmp_path,monkeypatch);_,_,p=task();freeze(p+'/independent-acceptance');assert get(p)['next_step']=='create_candidate'
    add(p,archive('main.py','return_value=1\n'));add(p,archive('main.py','return_value=2\n'))
    x=get(p);assert x['next_step']=='ambiguous_candidate' and x['head'] is None

def test_invalid_snapshot_and_unresolved(tmp_path,monkeypatch):
    pid,issue,p,_,root=setup_chain(tmp_path,monkeypatch)
    def blocked(*args):raise HTTPException(409,'unresolved')
    monkeypatch.setattr(guided_progress,'no_unresolved',blocked);assert get(p)['next_step']=='unresolved'
    with SessionLocal() as db:
        r=db.query(PrimarySnapshot).filter_by(project_id=pid,task=issue,revision=root).one();r.snapshot=b'bad';db.commit()
    assert client.get(p+'/guided-progress').status_code==409
    assert client.get(p+'/guided-progress/files?parent_revision='+root).status_code==409

def test_static_failure_and_ineligible_files(tmp_path,monkeypatch):
    _,_,p,_,_=setup_chain(tmp_path,monkeypatch)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        z.writestr('main.py','pass\n');z.writestr('huge.py','x'*13000);z.writestr('binary.py',b'\xff');z.writestr('notes.txt','note')
    rev=add(p,buf.getvalue());x=get(p,'/files?parent_revision='+rev);assert {f['path']:f['selectable'] for f in x['files']}=={'binary.py':False,'huge.py':False,'main.py':True}
    _,_,p,_,_=setup_chain(tmp_path,monkeypatch);cs=cases();cs[1]['path']='missing.py';freeze(p+'/independent-acceptance',cs);evidence(p+'/independent-acceptance');assert get(p)['next_step']=='static_failed'

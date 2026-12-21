from test_import_issue_review import setup, body, approve
from test_v20 import client
from app.main import app
from local_http import TestClient
from app.db import SessionLocal
from app.import_tasks import ImportTask
from sqlalchemy import select


def test_task_lifecycle():
    pid,root,i=setup(); base=root.replace('issue-reviews','remediation-tasks'); path=base+'/'+i
    assert client.get(path+'/preview').status_code==409
    assert approve(root+'/'+i,body()).status_code==200
    p=client.get(path+'/preview').json(); assert p['plan']['review']['acceptance']==body()['acceptance']
    assert client.get(base).json()['tasks']==[]
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==409
    assert client.get(base).json()['tasks'][0]['current']
    assert not client.get(base).json()['execution_allowed']
    assert approve(root+'/'+i,{'decision':'dismissed','rationale':'重新确认不适用'}).status_code==200
    assert not client.get(base).json()['tasks'][0]['current']
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==409
    assert client.post(f'/api/projects/{pid}/clone-template').status_code==409


def test_task_tamper_and_cross_project():
    pid,root,i=setup(); _,other,j=setup(); base=root.replace('issue-reviews','remediation-tasks');path=base+'/'+i
    assert approve(root+'/'+i,body()).status_code==200
    assert approve(other+'/'+j,body()).status_code==200
    p=client.get(path+'/preview').json()
    assert client.post(other.replace('issue-reviews','remediation-tasks')+'/'+j,json={'fingerprint':p['approval_fingerprint']}).status_code==409
    assert TestClient(app).get(base).status_code==401
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    with SessionLocal() as db:
        row=db.scalars(select(ImportTask).where(ImportTask.project_id==pid)).one(); row.payload='{}';db.commit()
    assert client.get(base).status_code==409


def test_structured_workflow_gate():
    pid,_,_=setup()
    assert client.post(f'/api/v40/projects/{pid}/workflows',json={'interview_id':1,'fingerprint':'x','title':'blocked workflow'}).status_code==409
    from app.baseline import verify
    from app.v20_models import WorkflowRun
    from fastapi import HTTPException
    import pytest
    with SessionLocal() as db:
        run=WorkflowRun(project_id=pid,title='legacy',input_text='legacy',status='in_progress')
        db.add(run);db.flush()
        with pytest.raises(HTTPException) as exc:
            verify(db,run.id)
        assert exc.value.status_code==409
        db.rollback()

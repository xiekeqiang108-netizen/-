from app import main as api
from app.db import SessionLocal
from app.v20_models import ExecutionProposal, TestRun as RunRecord
from app.v23_models import RepairAttempt
from app.quality import QualityEvidence, digest, manifest
from test_v20 import client, project_and_profile


def test_repair_review_gate(tmp_path,monkeypatch):
    project,profile=project_and_profile(); pid=project['id']
    source=tmp_path/'source'; stage=tmp_path/'stage'; source.mkdir(); stage.mkdir()
    (source/'app.py').write_text('x=1'); (stage/'app.py').write_text('x=2')
    monkeypatch.setattr(api,'_project_workspace',lambda p:source)
    monkeypatch.setattr(api,'_latest_staged_workspace',lambda *a:stage)
    with SessionLocal() as db:
        root=ExecutionProposal(project_id=pid,title='root',patch_text='old'); child=ExecutionProposal(project_id=pid,title='child',patch_text='new'); db.add_all([root,child]); db.flush()
        db.add(RepairAttempt(root_id=root.id,parent_id=root.id,child_id=child.id,number=1,status='passed'))
        t=RunRecord(project_id=pid,proposal_id=child.id,test_name='Docker isolated pytest',status='passed',exit_code=0); db.add(t); db.flush()
        db.add(QualityEvidence(proposal_id=child.id,test_id=t.id,fingerprint=digest(manifest(stage)),source_fingerprint=digest(manifest(source)),patch_fingerprint=digest(child.patch_text)))
        rid,cid=root.id,child.id; db.commit()
    base=f'/api/projects/{pid}/v2/proposals/'
    review=f'/api/v52/projects/{pid}/proposals/{cid}/review'
    assert 'superseded' in str(client.get(base+str(rid)+'/quality').json())
    assert client.post(base+str(cid)+'/decision',json={'approved':True}).status_code==409
    token=client.get(review).json()['fingerprint']
    assert client.post(review,json={'approved':True,'fingerprint':'wrong','note':'checked'}).status_code==409
    assert client.post(review,json={'approved':True,'fingerprint':token,'note':'checked'}).status_code==200
    assert client.get(base+str(cid)+'/quality').json()['eligible']
    (stage/'app.py').write_text('x=3')
    assert not client.get(base+str(cid)+'/quality').json()['eligible']


def test_untrusted_failure_cannot_trigger_repair(tmp_path,monkeypatch):
    project,profile=project_and_profile(); pid=project['id']
    monkeypatch.setattr(api,'_project_workspace',lambda p:tmp_path)
    monkeypatch.setattr(api,'_latest_staged_workspace',lambda *a:tmp_path)
    with SessionLocal() as db:
        p=ExecutionProposal(project_id=pid,title='root',patch_text='old'); db.add(p); db.flush(); rid=p.id
        db.add(RunRecord(project_id=pid,proposal_id=rid,test_name='Docker isolated pytest',status='failed',exit_code=1)); db.commit()
    r=client.post(f'/api/projects/{pid}/v2/proposals/{rid}/repair',json={'approved':True,'profile_id':profile})
    assert r.status_code==409 and 'evidence' in r.text

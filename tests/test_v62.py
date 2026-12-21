from app import main as api
from app.db import SessionLocal
from app.models import AIProfile
from app.v20_models import ExecutionProposal, TestRun as RunRecord
from app.v23_models import RepairAttempt
from app.quality import QualityEvidence, digest, manifest
from app.independent_review import RepairModel, identity
from test_v20 import client, project_and_profile


def test_independent_review(tmp_path,monkeypatch):
    project,author=project_and_profile(); _,reviewer=project_and_profile(); pid=project['id']
    source=tmp_path/'source'; stage=tmp_path/'stage'; source.mkdir(); stage.mkdir()
    (source/'app.py').write_text('x=1'); (stage/'app.py').write_text('x=2')
    monkeypatch.setattr(api,'_project_workspace',lambda p:source)
    monkeypatch.setattr(api,'_latest_staged_workspace',lambda *a:stage)
    with SessionLocal() as db:
        db.get(AIProfile,reviewer).model='distinct-reviewer'
        root=ExecutionProposal(project_id=pid,title='root',patch_text='old'); child=ExecutionProposal(project_id=pid,title='child',patch_text='new'); db.add_all([root,child]); db.flush()
        a=RepairAttempt(root_id=root.id,parent_id=root.id,child_id=child.id,number=1,status='passed'); db.add(a); db.flush()
        db.add(RepairModel(attempt_id=a.id,profile_id=author,identity=identity(db.get(AIProfile,author))))
        t=RunRecord(project_id=pid,proposal_id=child.id,test_name='Docker isolated pytest',status='passed',exit_code=0); db.add(t); db.flush()
        db.add(QualityEvidence(proposal_id=child.id,test_id=t.id,fingerprint=digest(manifest(stage)),source_fingerprint=digest(manifest(source)),patch_fingerprint=digest(child.patch_text)))
        cid=child.id; db.commit()
    human=f'/api/v52/projects/{pid}/proposals/{cid}/review'; ai=f'/api/v62/projects/{pid}/proposals/{cid}/review'; quality=f'/api/projects/{pid}/v2/proposals/{cid}/quality'
    fp=client.get(human).json()['fingerprint']; payload=dict(approved=True,fingerprint=fp,note='checked')
    assert client.post(human,json=payload).status_code==409
    assert client.post(ai,json=dict(payload,profile_id=author)).status_code==409
    async def reject(*args): return '{"approved":true,"findings":["bug"]}'
    monkeypatch.setattr(api,'_call_ai',reject)
    assert not client.post(ai,json=dict(payload,profile_id=reviewer)).json()['approved']
    assert client.post(human,json=payload).status_code==409
    async def accept(*args): return '{"approved":true,"findings":[]}'
    monkeypatch.setattr(api,'_call_ai',accept)
    assert client.post(ai,json=dict(payload,profile_id=reviewer)).json()['approved']
    assert not client.get(quality).json()['eligible']
    assert client.post(human,json=payload).status_code==200
    assert client.get(quality).json()['eligible']
    (stage/'app.py').write_text('x=3')
    assert not client.get(quality).json()['eligible']

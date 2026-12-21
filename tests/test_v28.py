from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import Project, Requirement
import uuid

def test_acceptance():
    with SessionLocal() as db:
        p=Project(name=str(uuid.uuid4()),slug=str(uuid.uuid4())); q=Project(name=str(uuid.uuid4()),slug=str(uuid.uuid4())); db.add_all([p,q]); db.flush(); r=Requirement(project_id=p.id,code='R1',title='Example'); db.add(r); db.commit(); pid,qid,rid=p.id,q.id,r.id
    c=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="}); url=f'/api/projects/{pid}/acceptance'; other=f'/api/projects/{qid}/acceptance'
    assert c.get(url).json()['percent']==0
    assert c.post(other+'/criteria',json={'requirement_id':rid,'text':'works correctly'}).status_code==404
    cid=c.post(url+'/criteria',json={'requirement_id':rid,'text':'works correctly'}).json()['id']
    path=f'/criteria/{cid}/verdicts'
    assert c.post(other+path,json={'passed':True,'note':'manual check'}).status_code==404
    assert c.post(url+path,json={'passed':True,'note':'manual check','test_id':999999}).status_code==404
    assert c.post(url+path,json={'passed':True,'note':'manual check'}).status_code==200
    assert c.get(url).json()['percent']==100
    assert c.post(url+path,json={'passed':False,'note':'regression found'}).status_code==200
    assert c.get(url).json()['percent']==0
    with SessionLocal() as db:
        db.get(Requirement,rid).title='Changed'; db.commit()
    assert c.post(url+path,json={'passed':True,'note':'manual check'}).status_code==409
    assert c.get(url).json()['requirements'][0]['criteria'][0]['state']=='stale'

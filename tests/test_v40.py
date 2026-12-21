from test_v20 import client, project_and_profile
from app.interview import QUESTIONS
from app.db import SessionLocal
from app.v20_models import WorkflowRun

def test_baseline_binding():
    p,profile=project_and_profile(); pid=p['id']; url=f'/api/v33/projects/{pid}/interviews'
    req=client.post(url,json={'brief':'test baseline','answers':{k:'confirmed' for k in QUESTIONS}}).json()
    path=f'/api/v40/projects/{pid}/workflows'; body={'interview_id':req['id'],'fingerprint':req['fingerprint'],'title':'Bound workflow'}
    assert client.post(path,json=body).status_code==409
    assert client.post(f"{url}/{req['id']}/decision",json={'fingerprint':req['fingerprint'],'approved':True}).status_code==200
    assert client.post(path,json={**body,'fingerprint':'wrong'}).status_code==409
    r=client.post(path,json=body); assert r.status_code==200,r.text
    wid=r.json()['workflow_id']
    assert client.post(f'/api/projects/{pid}/v2/proposals',json={'title':'bypass','patch_text':'patch text','workflow_id':wid}).status_code==409
    other,_=project_and_profile(); assert client.post(f"/api/v40/projects/{other['id']}/workflows",json=body).status_code==404
    step=next(x for x in client.get(f'/api/projects/{pid}/v2/workflows').json() if x['workflow']['id']==wid)['steps'][0]['id']
    with SessionLocal() as db:
        db.get(WorkflowRun,wid).input_text='tampered'; db.commit()
    assert client.post(f'/api/v2/workflows/{wid}/steps/{step}/run',json={'profile_id':profile}).status_code==409

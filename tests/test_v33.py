from test_v20 import project_and_profile, client
from app.interview import QUESTIONS, EXTRA

def test_interview():
    p,_=project_and_profile(); other,_=project_and_profile()
    url=f"/api/v33/projects/{p['id']}/interviews"
    other_url=f"/api/v33/projects/{other['id']}/interviews"
    data={'project_type':'ai','brief':'Build listing software'}
    r=client.post(url,json=data); assert r.status_code==200
    first=r.json(); assert len(first['missing'])==9
    path=f"{url}/{first['id']}/decision"
    assert client.post(path,json={'fingerprint':first['fingerprint'],'approved':True}).status_code==409
    assert client.post(other_url,json={**data,'parent_id':first['id']}).status_code==404
    assert client.post(path,json={'fingerprint':first['fingerprint'],'approved':False}).status_code==200
    data['answers']={k:'Confirmed by user' for k in QUESTIONS | EXTRA['ai']}
    r=client.post(url,json={**data,'parent_id':first['id']}).json()
    assert not r['missing']
    path=f"{url}/{r['id']}/decision"
    assert client.post(path,json={'fingerprint':'bad','approved':True}).status_code==409
    assert client.post(path,json={'fingerprint':r['fingerprint'],'approved':True}).json()['state']=='approved'
    assert client.post(path,json={'fingerprint':r['fingerprint'],'approved':False}).status_code==409
    assert len(client.get(url).json())==2
    assert client.get(other_url).json()==[]

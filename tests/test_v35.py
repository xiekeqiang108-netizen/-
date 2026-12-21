from test_v20 import client, project_and_profile

def test_learning_lifecycle():
    p,_=project_and_profile(); other,_=project_and_profile()
    pid=p['id']; url=f'/api/v35/projects/{pid}/lessons'
    t=client.post(f'/api/projects/{pid}/v2/test-runs',json={'test_name':'manual','status':'passed','exit_code':0}).json()
    data={'test_id':t['id'],'title':'Lesson','body':'Check inputs'}
    r=client.post(url,json=data); assert r.status_code==200,r.text
    x=r.json(); assert x['evidence_level']=='unverified'
    assert client.post(url,json=data).status_code==409
    assert client.post(f"/api/v35/projects/{other['id']}/lessons",json=data).status_code==404
    a=f"{url}/{x['id']}/approve"
    assert client.post(a,json={'fingerprint':'wrong'}).status_code==409
    assert client.post(a,json={'fingerprint':x['fingerprint'],'global_scope':True}).status_code==409
    assert client.post(a,json={'fingerprint':x['fingerprint']}).status_code==200
    assert client.post(a,json={'fingerprint':x['fingerprint']}).status_code==409
    ctx=f'/api/projects/{pid}/knowledge/context'
    assert 'Check inputs' in client.get(ctx).json()['context']
    assert client.post(f"{url}/{x['id']}/withdraw").status_code==200
    assert 'Check inputs' not in client.get(ctx).json()['context']

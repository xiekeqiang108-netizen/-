import pytest
from test_v20 import client, project_and_profile

@pytest.mark.parametrize('state,code',[('passed',0),('failed',1)])
def test_extract(state,code):
    p,_=project_and_profile(); other,_=project_and_profile(); pid=p['id']
    t=client.post(f'/api/projects/{pid}/v2/test-runs',json={'test_name':'manual','status':state,'exit_code':code,'output':'SECRET_RAW_LOG'}).json()
    url=f'/api/v46/projects/{pid}/learning/tests/{t["id"]}/extract'
    r=client.post(url); assert r.status_code==200,r.text
    x=r.json(); assert x['status']=='draft' and x['evidence_level']=='unverified'
    assert 'SECRET_RAW_LOG' not in x['body']
    assert client.post(url).status_code==409
    assert client.post(url.replace(f'/projects/{pid}/',f'/projects/{other["id"]}/')).status_code==404
    ctx=f'/api/projects/{pid}/knowledge/context'
    assert x['title'] not in client.get(ctx).json()['context']
    a=f'/api/v35/projects/{pid}/lessons/{x["id"]}/approve'
    assert client.post(a,json={'fingerprint':x['fingerprint'],'global_scope':True}).status_code==409
    assert client.post(a,json={'fingerprint':x['fingerprint']}).status_code==200
    assert x['title'] in client.get(ctx).json()['context']
    assert client.post(a.replace('/approve','/withdraw')).status_code==200
    assert x['title'] not in client.get(ctx).json()['context']

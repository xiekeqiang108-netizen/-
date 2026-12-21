from test_v20 import client, project_and_profile

def test_feedback():
    p,_=project_and_profile(); other,_=project_and_profile(); pid=p['id']
    def test():
        return client.post(f'/api/projects/{pid}/v2/test-runs',json={'test_name':'manual','status':'passed','exit_code':0,'output':'ok'}).json()['id']
    tid=test(); base=f'/api/v35/projects/{pid}/lessons'
    x=client.post(base,json={'test_id':tid,'title':'lesson','body':'review outcome'}).json()
    url=f'/api/v56/projects/{pid}/lessons/{x["id"]}/feedback'
    payload={'test_id':test(),'outcome':'unhelpful'}
    assert client.post(url,json=payload).status_code==404
    assert client.post(f'{base}/{x["id"]}/approve',json={'fingerprint':x['fingerprint']}).status_code==200
    assert client.post(url,json={'test_id':tid,'outcome':'helpful'}).status_code==409
    assert client.post(url,json=payload).status_code==200
    assert client.post(url,json=payload).status_code==409
    assert client.post(url,json={'test_id':test(),'outcome':'unhelpful'}).status_code==200
    s=client.get(url).json(); assert s['recommendation']=='review' and s['runner_pass_count']==0
    assert client.get(url.replace(f'/projects/{pid}/',f'/projects/{other["id"]}/')).status_code==404
    assert client.post(f'{base}/{x["id"]}/withdraw').status_code==200
    assert client.get(url).json()['recommendation']=='inactive'
    assert client.post(url,json={'test_id':test(),'outcome':'helpful'}).status_code==409

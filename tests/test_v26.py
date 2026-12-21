from local_http import TestClient
from app.main import app
from uuid import uuid4

client=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})
def new_project():
    name='knowledge-'+uuid4().hex
    return client.post('/api/projects',json={'name':name,'slug':name}).json()['id']
def test_knowledge_lifecycle():
    a,b=new_project(),new_project()
    path=f'/api/projects/{a}/knowledge'
    data={'kind':'decision','title':'unique '+uuid4().hex,'body':'local context','source':'manual'}
    x=client.post(path,json=data).json(); kid=x['id']
    assert kid not in client.get(path+'/context').json()['ids']
    assert client.post(f'/api/projects/{b}/knowledge/{kid}/decision?approved=true').status_code==404
    assert client.post(f'{path}/{kid}/decision?approved=true').status_code==200
    assert kid in client.get(path+'/context').json()['ids']
    assert kid not in client.get(f'/api/projects/{b}/knowledge/context').json()['ids']
    y=client.post(path,json={**data,'previous_id':kid,'body':'revised'}).json()['id']
    assert client.post(f'{path}/{y}/decision?approved=true').status_code==200
    ids=client.get(path+'/context').json()['ids']; assert y in ids and kid not in ids

def test_global_and_budget():
    a,b=new_project(),new_project(); path=f'/api/projects/{a}/knowledge'
    title=uuid4().hex
    kid=client.post(path,json={'kind':'practice','title':title,'body':'x'*200,'source':'manual','global_scope':True}).json()['id']
    client.post(f'{path}/{kid}/decision?approved=true')
    other=f'/api/projects/{b}/knowledge/context'
    assert kid in client.get(other,params={'q':title}).json()['ids']
    assert kid not in client.get(other,params={'q':title,'budget':100}).json()['ids']

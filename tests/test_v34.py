from app.integration import index
from test_v20 import client, project_and_profile

def test_index(tmp_path):
    (tmp_path/'a.py').write_text('import os\nfrom .b import c\ndef f(): pass\n')
    (tmp_path/'.env').write_text('SECRET=abc')
    assert index(tmp_path)==[{'path':'a.py','imports':['os','.b'],'symbols':['f'],'protected':False}]

def test_bridge_rejects_unapproved():
    p,_=project_and_profile()
    w=client.post(f"/api/projects/{p['id']}/v2/workflows",json={'title':'Bridge','input_text':'Build a sample project'}).json()['workflow']['id']
    url=f"/api/v34/projects/{p['id']}/workflows/{w}/proposal-preview"
    assert client.get(url).status_code==409
    assert client.post(f'/api/v32/workflows/{w}/enable').status_code==200
    assert client.get(url).status_code==409

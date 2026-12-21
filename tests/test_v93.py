import asyncio
import pytest
from app import main
from app.code_context import context, snapshot
from app.db import SessionLocal
from app.models import AIProfile
from app.model_gateway import complete
from test_v20 import client, project_and_profile


def test_source_context_real_workflow(monkeypatch):
    project, profile_id=project_and_profile(); other,_=project_and_profile(); pid=project['id']
    root=main.ROOT/'projects'/project['slug']; (root/'core.py').write_text('VALUE = 719')
    url=f'/api/v93/projects/{pid}/source-context'
    preview=client.post(url+'/preview',json={'files':['core.py']}); assert preview.status_code==200,preview.text
    req={'files':['core.py'],'fingerprint':preview.json()['fingerprint'],'approved':True}
    assert client.post(f'/api/v93/projects/{other["id"]}/source-context/authorize',json=req).status_code==409
    assert client.post(url+'/authorize',json=req).status_code==200
    calls=[]
    async def fake(profile,system,user,project_id):
        calls.append(user); return 'draft'
    monkeypatch.setattr(main,'_call_ai',fake)
    r=client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'core change','input_text':'Change core module value safely'}).json()
    for step in r['steps']:
        resp=client.post(f'/api/v2/workflows/{r["workflow"]["id"]}/steps/{step["id"]}/run',json={'profile_id':profile_id})
        assert resp.status_code==200,resp.text
    assert 'VALUE = 719' in calls[3] and all('VALUE = 719' not in c for i,c in enumerate(calls) if i!=3)
    with SessionLocal() as db:
        remote=AIProfile(name='remote93',provider='openai-compatible',base_url='https://example.com/v1',model='mock',api_key_env='')
        with pytest.raises(ValueError,match='local models'):
            asyncio.run(complete(remote,[{'role':'user','content':'synthetic'}],project_id=pid))
        (root/'core.py').write_text('VALUE = 720')
        with pytest.raises(main.HTTPException,match='snapshot changed'): context(db,pid,'core',6000)


def test_source_path_and_secret_guard(tmp_path):
    (tmp_path/'core.py').write_text('password = "abcdefghijk"')
    with pytest.raises(ValueError): snapshot(tmp_path,['core.py'])
    with pytest.raises(ValueError): snapshot(tmp_path,['../core.py'])
    (tmp_path/'core.py').write_text('VALUE=1')
    with pytest.raises(ValueError): snapshot(tmp_path,['core.py','CORE.py'])

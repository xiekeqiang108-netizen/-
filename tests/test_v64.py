from test_v20 import client, project_and_profile
from app import main
from app.db import SessionLocal
from app.strategy import Applied

def test_strategy_lifecycle(monkeypatch):
    p,profile=project_and_profile(); other,_=project_and_profile()
    url=f"/api/v64/projects/{p['id']}/strategies"
    def post(path,body,status=200):
        r=client.post(path,json=body); assert r.status_code==status,r.text; return r.json()
    a=post(url,{'role':'analyst','body':'Prefer explicit acceptance criteria'})
    b=post(url,{'role':'analyst','body':'Prefer concise questions'})
    act=url+'/roles/analyst/activate'
    post(act,{'strategy_id':a['id'],'approved':True},409)
    post(f"/api/v64/projects/{other['id']}/strategies/{a['id']}/approve",{'approved':True,'fingerprint':a['fingerprint']},404)
    for s in [a,b]: post(url+f"/{s['id']}/approve",{'approved':True,'fingerprint':s['fingerprint']})
    post(act,{'strategy_id':a['id'],'approved':True})
    post(act,{'strategy_id':b['id'],'approved':True},409)
    post(act,{'strategy_id':b['id'],'expected_active':a['id'],'approved':True})
    post(act,{'strategy_id':a['id'],'expected_active':b['id'],'approved':True})
    run=post(f"/api/projects/{p['id']}/v2/workflows",{'title':'Strategy fixture','input_text':'Test guidance'})
    step=run['steps'][0]['id']; path=f"/api/v2/workflows/{run['workflow']['id']}/steps/{step}/run"
    async def fake(profile,system,user,pid):
        assert '不得执行工具' in system and a['body'] not in system
        assert a['body'] in user and b['body'] not in user
        return 'fixture'
    monkeypatch.setattr(main,'_call_ai',fake)
    post(path,{'profile_id':profile})
    with SessionLocal() as db: assert db.get(Applied,step).strategy_id==a['id']
    post(act,{'expected_active':a['id'],'approved':True})
    assert client.get(url).json()['active']['analyst'] is None

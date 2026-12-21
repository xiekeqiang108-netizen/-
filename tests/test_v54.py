from app.main import app  # initialize isolated test schema before direct gateway calls
import asyncio
import json
from types import SimpleNamespace
import pytest
from app import model_gateway as g
from app.project_policy import authorize_project


def test_project_grant(monkeypatch):
    p=SimpleNamespace(id=7,base_url='https://example.com/v1',model='m',api_key_env='KEY_A')
    grant={'profile_id':7,'endpoint':p.base_url,'model':'m','credential':'KEY_A','cloud':True}
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS',json.dumps({'12':[grant]}))
    authorize_project(p,12,False)
    for pid in (None,13,True):
        with pytest.raises(ValueError): authorize_project(p,pid,False)
    p.model='changed'
    with pytest.raises(ValueError): authorize_project(p,12,False)


def test_gateway_project_boundary(monkeypatch):
    # Use fresh real ordinary projects instead of hard-coded IDs that may
    # belong to an inspection-only import created by earlier tests.
    from test_v20 import project_and_profile
    allowed,profile_id=project_and_profile()
    denied,_=project_and_profile()
    p=SimpleNamespace(id=profile_id,base_url='https://example.com/v1',model='m',api_key_env='KEY_A')
    monkeypatch.setenv('KEY_A','dummy')
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1')
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','999')
    monkeypatch.setenv('UDF_MONTHLY_CLOUD_CALLS','999')
    monkeypatch.setenv('UDF_CLOUD_ENDPOINTS',json.dumps([p.base_url]))
    monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS',json.dumps({'KEY_A':p.base_url}))
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS',json.dumps({str(allowed['id']):[{'profile_id':p.id,'endpoint':p.base_url,'model':'m','credential':'KEY_A','cloud':True}]}))
    monkeypatch.setenv("UDF_USD_BUDGET",json.dumps({"daily":1,"monthly":10,"projects":{str(allowed['id']):1},"prices":{str(p.id):{"endpoint":p.base_url,"model":p.model,"input":1,"output":1}}}))
    calls=[]
    class Client:
        def __init__(self,**kw): calls.append(1)
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,url,**kw):
            assert kw['headers']['Authorization']=='Bearer dummy'
            return g.httpx.Response(200,request=g.httpx.Request('POST',url),json={'choices':[{'message':{'content':'OK'}}]})
    monkeypatch.setattr(g.httpx,'AsyncClient',Client)
    with pytest.raises(RuntimeError): asyncio.run(g.complete(p,[],project_id=denied['id']))
    assert not calls
    assert asyncio.run(g.complete(p,[],project_id=allowed['id']))=='OK'
    assert calls==[1]

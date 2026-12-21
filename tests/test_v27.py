import asyncio
from types import SimpleNamespace
import pytest
from app.model_gateway import local_endpoint, complete, policy, lock
from app.main import app
from local_http import TestClient

def profile(url): return SimpleNamespace(id=1,base_url=url,api_key_env='TEST_KEY',model='test')
def test_endpoint():
    assert local_endpoint('http://127.0.0.1:11434/v1')
    assert not local_endpoint('https://example.com/v1')
    with pytest.raises(ValueError): local_endpoint('http://example.com/v1')
    with pytest.raises(ValueError): local_endpoint('https://127.0.0.1@example.com/v1')
def test_cloud_default(monkeypatch):
    monkeypatch.delenv('UDF_ALLOW_CLOUD',raising=False)
    with pytest.raises(ValueError,match='Cloud disabled'): asyncio.run(complete(profile('https://example.com/v1'),[]))
def test_budget(monkeypatch):
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1'); monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','0')
    with pytest.raises(ValueError,match='limit'): asyncio.run(complete(profile('https://example.com/v1'),[]))
def test_input_limit():
    with pytest.raises(ValueError,match='character'): asyncio.run(complete(profile('http://127.0.0.1:11434/v1'),[{'content':'a'*24001}]))
def test_busy():
    lock.acquire()
    try:
        with pytest.raises(RuntimeError,match='busy'): asyncio.run(complete(profile('http://127.0.0.1:11434/v1'),[]))
    finally: lock.release()
def test_routes():
    c=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})
    for route in ('policy','usage','recommend'): assert c.get('/api/v27/'+route).status_code==200

def test_success_usage(monkeypatch):
    import app.model_gateway as g
    class Client:
        def __init__(self,**kw): assert kw['trust_env'] is False
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,url,**kw):
            assert kw['json']['max_tokens']==2048
            return g.httpx.Response(200,request=g.httpx.Request('POST',url),json={'choices':[{'message':{'content':'OK'}}],'usage':{'prompt_tokens':12,'completion_tokens':2}})
    monkeypatch.setattr(g.httpx,'AsyncClient',Client)
    assert asyncio.run(complete(profile('http://127.0.0.1:11434/v1'),[{'content':'hello'}]))=='OK'
    assert g.usage()[0]['prompt_tokens']==12

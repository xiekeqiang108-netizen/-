import asyncio
import json
from types import SimpleNamespace
import pytest
from app.outbound_policy import authorize_payload
from app import model_gateway as g
from app.main import app  # initialize isolated test database
from app.budget import BudgetReservation
from app.db import SessionLocal
from sqlalchemy import select, func

@pytest.mark.parametrize('content', ['Contact buyer@example.com', 'password = secret1234', '-----BEGIN PRIVATE KEY-----', 'sk-'+'a'*24, 'ＡＰＩ＿ＫＥＹ：abcdefghijk'])
def test_sensitive_patterns(content):
    with pytest.raises(ValueError, match='Outbound sensitive data policy denied'):
        authorize_payload([{'role':'user','content':content}])


def test_outbound_before_network_and_budget(monkeypatch):
    # Avoid imported-project IDs reserved by earlier test cases.
    from test_v20 import project_and_profile
    project,profile_id=project_and_profile()
    pid=project['id']
    p=SimpleNamespace(id=profile_id,base_url='https://example.com/v1',model='test',api_key_env='V76_KEY')
    monkeypatch.setenv('V76_KEY','synthetic-credential-123')
    monkeypatch.setenv('UDF_ALLOW_CLOUD','1')
    monkeypatch.setenv('UDF_DAILY_CLOUD_CALLS','999')
    monkeypatch.setenv('UDF_MONTHLY_CLOUD_CALLS','999')
    monkeypatch.setenv('UDF_CLOUD_ENDPOINTS',json.dumps([p.base_url]))
    monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS',json.dumps({'V76_KEY':p.base_url}))
    monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS',json.dumps({str(pid):[dict(profile_id=p.id,endpoint=p.base_url,model=p.model,credential=p.api_key_env,cloud=True)]}))
    monkeypatch.setenv('UDF_USD_BUDGET',json.dumps(dict(daily=1,monthly=1,projects={str(pid):1},prices={str(p.id):dict(endpoint=p.base_url,model=p.model,input=1,output=1)})))
    calls=[]
    class Client:
        def __init__(self,**kwargs): calls.append(1)
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,url,**kwargs):
            return g.httpx.Response(200,request=g.httpx.Request('POST',url),json={'choices':[{'message':{'content':'OK'}}]})
    monkeypatch.setattr(g.httpx,'AsyncClient',Client)
    def count():
        with SessionLocal() as db: return db.scalar(select(func.count(BudgetReservation.id)))
    before=count()
    for content in ('synthetic-credential-123','buyer@example.com','password=abcdefghijk'):
        with pytest.raises(RuntimeError): asyncio.run(g.complete(p,[dict(role='user',content=content)],project_id=pid))
    assert calls==[] and count()==before
    assert asyncio.run(g.complete(p,[dict(role='user',content='Write a unit test for addition')],project_id=pid))=='OK'
    assert calls==[1] and count()==before+1

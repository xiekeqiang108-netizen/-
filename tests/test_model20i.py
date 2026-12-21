import asyncio
import httpx
import pytest
from uuid import uuid4
from app import model_gateway as g
from app.db import SessionLocal
from app.models import AIProfile
from test_v20 import client,project_and_profile
from test_close35_13 import cloud,totals
from test_udf25_r10b import setup


def pair():
    project,first=project_and_profile()
    pid=project['id']
    with SessionLocal() as db:
        other=AIProfile(name=uuid4().hex,base_url='http://127.0.0.1:9898/v1',model='backup',api_key_env='')
        db.add(other)
        db.commit()
        second=other.id
    path=f'/api/projects/{pid}'
    opts={x['id']:x['pin'] for x in client.get(path+'/local-options').json()}
    return path+'/ai/prd',dict(profile_id=first,input_text='private requirements draft',local_switch=dict(
        primary=opts[first],backup_id=second,backup=opts[second],project_id=pid,approved=True))


def fake(monkeypatch,kind):
    calls=[]
    class Mock:
        def __init__(self,**kw): pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,url,**kw):
            calls.append(url)
            if len(calls)==1:
                if kind=='connect':raise httpx.ConnectError('offline')
                if kind=='timeout':raise httpx.ReadTimeout('timeout')
                if kind=='server':return httpx.Response(503,request=httpx.Request('POST',url))
            return httpx.Response(200,request=httpx.Request('POST',url),json={
                'choices':[{'message':{'content':'draft'}}],
                'usage':{'prompt_tokens':None,'completion_tokens':-1}})
    monkeypatch.setattr(g.httpx,'AsyncClient',Mock)
    return calls


def test_local_failover(monkeypatch):
    path,body=pair()
    calls=fake(monkeypatch,'connect')
    result=client.post(path,json=body)
    assert result.status_code==200,result.text
    assert result.json()['model_name']=='backup' and len(calls)==2
    rows=g.attempts(body['local_switch']['project_id'])
    assert [x['outcome'] for x in rows]==['usage_unknown','connect_failed']
    assert rows[0]['prompt_tokens'] is None and body['input_text'] not in str(rows)


@pytest.mark.parametrize('mode',['timeout','server','unapproved','changed','secret','same','wrong_project'])
def test_fail_closed(monkeypatch,mode):
    path,body=pair()
    switch=body['local_switch']
    if mode=='unapproved':switch['approved']=False
    if mode=='changed':
        with SessionLocal() as db:
            db.get(AIProfile,switch['backup_id']).base_url='https://example.invalid/v1'
            db.commit()
    if mode=='same':switch['backup_id']=body['profile_id']
    if mode=='wrong_project':switch['project_id']+=1
    if mode=='secret':body['input_text']='sk-'+'x'*32
    calls=fake(monkeypatch,mode)
    assert client.post(path,json=body).status_code in (409,502)
    assert len(calls)==int(mode in ('timeout','server'))


def test_cloud_timeout_review(cloud):
    pid,profile,calls=cloud
    msg=[dict(role='user',content='synthetic private input')]
    with pytest.raises(RuntimeError):asyncio.run(g.complete(profile,msg,10,pid))
    after=totals()
    with pytest.raises(RuntimeError,match='review'):asyncio.run(g.complete(profile,msg,20,pid))
    assert len(calls)==1 and totals()==after
    row=g.attempts(pid,True)[0]
    assert row['outcome']=='timeout_unknown' and row['reserved_micros']>0 and msg[0]['content'] not in str(row)
    url='/api/v27/projects/{}/attempts/'+str(row['id'])+'/review'
    for project,confirm,code in [(pid+1,True,409),(pid,False,409),(pid,True,200),(pid,True,409)]:
        assert client.post(url.format(project),json={'confirmed':confirm}).status_code==code
    assert not g.attempts(pid,True) and totals()==after and len(calls)==1
    with pytest.raises(RuntimeError):asyncio.run(g.complete(profile,msg,10,pid))
    assert len(calls)==2


def test_approval_rechecked_before_switch(monkeypatch):
    path,body=pair()
    calls=[]
    async def unavailable(*args,**kwargs):
        calls.append(1)
        with SessionLocal() as db:
            db.get(AIProfile,body['local_switch']['backup_id']).model='replacement'
            db.commit()
        raise g.LocalUnavailable()
    monkeypatch.setattr('app.main._call_ai',unavailable)
    assert client.post(path,json=body).status_code==409
    assert calls==[1]


def test_no_implicit_backup(monkeypatch):
    path,body=pair()
    del body['local_switch']
    calls=fake(monkeypatch,'connect')
    assert client.post(path,json=body).status_code==502
    assert len(calls)==1


def test_unfinished_reservation_blocks_until_review(cloud):
    pid,p,calls=cloud
    messages=[dict(role='user',content='pending request')]
    with SessionLocal() as db:
        uid,_=g.admit_cloud(db,p,pid,messages,10)
    with pytest.raises(RuntimeError,match='review'):
        asyncio.run(g.complete(p,messages,10,pid))
    url=f'/api/v27/projects/{pid}/attempts/{uid}/review'
    with g.lock:
        assert client.post(url,json=dict(confirmed=True)).status_code==409
    assert client.post(url,json=dict(confirmed=True)).status_code==200
    assert not calls and not g.attempts(pid,True)

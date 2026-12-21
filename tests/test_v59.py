from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from test_v20 import client
from app.db import SessionLocal
from sqlalchemy import text


def test_parallel_project_knowledge():
    prefix=uuid4().hex
    def worker(i):
        slug=f'stress-{prefix}-{i}'
        r=client.post('/api/projects',json={'name':slug,'slug':slug,'description':'stress'})
        assert r.status_code==200,r.text
        pid=r.json()['id']; path=f'/api/projects/{pid}/knowledge'
        ids=[]
        for j in range(8):
            r=client.post(path,json={'kind':'practice','title':slug,'body':f'{slug}-{j}','source':'stress'})
            assert r.status_code==200,r.text
            kid=r.json()['id']; ids.append(kid)
            assert client.post(f'{path}/{kid}/decision?approved=true').status_code==200
        for _ in range(5):
            r=client.get(path+'/context',params={'q':prefix,'budget':12000})
            assert r.status_code==200,r.text
            assert set(r.json()['ids'])==set(ids)
        return pid,ids
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(worker,range(12)))
    assert len({pid for pid,_ in results})==12
    assert len({kid for _,ids in results for kid in ids})==96
    with SessionLocal() as db:
        assert db.execute(text('PRAGMA quick_check')).scalar()=='ok'


def test_context_budget_includes_separators():
    slug='budget-'+uuid4().hex
    pid=client.post('/api/projects',json={'name':slug,'slug':slug,'description':'stress'}).json()['id']
    path=f'/api/projects/{pid}/knowledge'
    for _ in range(4):
        kid=client.post(path,json={'kind':'practice','title':slug,'body':'x'*100,'source':'stress'}).json()['id']
        assert client.post(f'{path}/{kid}/decision?approved=true').status_code==200
    full=client.get(path+'/context',params={'q':slug}).json()['context']
    budget=len(full)-3
    r=client.get(path+'/context',params={'q':slug,'budget':budget}).json()
    assert len(r['context'])<=budget

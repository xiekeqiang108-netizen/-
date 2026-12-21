"""Trusted synthetic business fixtures; no generated code or network execution."""
import shutil
import sqlite3
import subprocess
import sys
import pytest
from app.bootstrap import initialize
from app.delivery import clean, deliver
from app.quality import manifest, digest
from app.db_migration import rehearse
from test_v20 import client, project_and_profile

CASES = [
    ('listing', 'def valid(s):\n    return bool(s.strip()) and len(s)<=68\n', 'assert valid("a"*68) and not valid("a"*69) and not valid(" ")'),
    ('erp', 'def total(rows, store):\n    return sum(cents for owner,cents in rows if owner==store)\n', 'assert total([("A",100),("B",900),("A",200)],"A")==300'),
    ('sku', 'def available(colors):\n    return [c for c,sizes in colors.items() if sizes and all(sizes.values())]\n', 'assert available({"red":{"S":True,"M":False},"blue":{"S":True,"M":True},"empty":{}})==["blue"]'),
    ('knowledge', 'def retrieve(rows, project):\n    return [body for owner,state,body in rows if owner==project and state=="approved"]\n', 'assert retrieve([(1,"approved","yes"),(2,"approved","other"),(1,"draft","no")],1)==["yes"]'),
]

@pytest.mark.parametrize('name,source,assertion', CASES, ids=[c[0] for c in CASES])
def test_business_delivery(tmp_path,name,source,assertion):
    root=tmp_path/name; root.mkdir(); initial=initialize(root)['commit']
    stage=tmp_path/'stage'; shutil.copytree(root,stage,ignore=shutil.ignore_patterns('.git'))
    (stage/'business.py').write_text(source,encoding='utf-8')
    # Execute only the hardcoded trusted fixture, not AI-generated content.
    subprocess.run([sys.executable,'-B','-c', 'from business import *\n'+assertion],cwd=stage,check=True,timeout=10)
    assert not (root/'business.py').exists()
    token=digest([manifest(root),manifest(stage),'fixture',initial])
    result=deliver(root,stage,'fixture',token,tmp_path/'journal')
    assert result['state']=='delivered' and clean(root)!=initial
    subprocess.run([sys.executable,'-B','-c','from business import *\n'+assertion],cwd=root,check=True,timeout=10)


def test_erp_rehearsal(tmp_path):
    path=tmp_path/'orders.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE orders(store TEXT, cents INTEGER)')
        db.executemany('INSERT INTO orders VALUES (?,?)',[('A',100),('B',900)])
    before=path.read_bytes()
    result=rehearse(path,[{'table':'orders','column':'note','type':'TEXT'}])
    assert result['restore_verified'] and not result['production_applied']
    assert path.read_bytes()==before


def test_project_knowledge_boundary():
    a,_=project_and_profile(); b,_=project_and_profile()
    pid=a['id']; other=b['id']
    t=client.post(f'/api/projects/{pid}/v2/test-runs',json={'test_name':'fixture','status':'passed','exit_code':0,'output':'private fixture'}).json()
    x=client.post(f'/api/v46/projects/{pid}/learning/tests/{t["id"]}/extract').json()
    r=client.post(f'/api/v35/projects/{pid}/lessons/{x["id"]}/approve',json={'fingerprint':x['fingerprint']})
    assert r.status_code==200,r.text
    assert x['title'] in client.get(f'/api/projects/{pid}/knowledge/context').json()['context']
    assert x['title'] not in client.get(f'/api/projects/{other}/knowledge/context').json()['context']

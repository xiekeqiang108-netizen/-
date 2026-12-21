import hashlib
import pytest
from fastapi import HTTPException
from app.component_packages import validate, Package
from app.db import SessionLocal
from test_v20 import client, project_and_profile

@pytest.mark.parametrize('files',[
    {'pkg/__init__.py':'','pkg/../evil.py':'x=1'},
    {'pkg/__init__.py':'','pkg/CON.py':'x=1'},
    {'pkg/__init__.py':'','pkg/sub/code.py':'x=1'},
    {'pkg/__init__.py':'','pkg/sub.py':'x=1','pkg/sub/__init__.py':''},
    {'pkg/__init__.py':'','pkg/core.py':'def broken('},
])
def test_invalid_package(files):
    with pytest.raises(HTTPException): validate('pkg',files)

def test_package_versions_and_grants():
    p,_=project_and_profile(); q,_=project_and_profile()
    a=f'/api/v84/projects/{p["id"]}/packages'; b=f'/api/v84/projects/{q["id"]}/packages'
    def create(name,version='1.0.0',deps=(),expected=200):
        files={name+'/__init__.py':'',name+'/core.py':'VALUE=1\n'}
        r=client.post(a,json=dict(name=name,version=version,files=files,dependencies=list(deps)))
        assert r.status_code==expected,r.text
        return r.json()
    def action(c,what,target=False):
        body=dict(approved=True,fingerprint=c['fingerprint'])
        if target: body['target_id']=q['id']
        return client.post(f'{a}/{c["id"]}/{what}',json=body)
    def preview(c,url=b): return client.post(url+'/preview',json=dict(component_id=c['id'],fingerprint=c['fingerprint']))
    dep=create('helper'); assert action(dep,'approve').status_code==200
    other=create('helper','2.0.0'); assert action(other,'approve').status_code==200
    create('conflict',deps=[dep['id'],other['id']],expected=409)
    top=create('business',deps=[dep['id']]); assert action(top,'approve').status_code==200
    assert action(top,'grant',True).status_code==404
    assert action(dep,'grant',True).status_code==200
    assert action(top,'grant',True).status_code==200
    r=preview(top); assert r.status_code==200,r.text
    data=r.json(); assert len(data['files'])==4 and not data['executed'] and not data['workspace_modified']
    assert top['manifest']['business/core.py']==hashlib.sha256(b'VALUE=1\n').hexdigest()
    assert action(dep,'revoke',True).status_code==200 and preview(top).status_code==404
    assert action(dep,'grant',True).status_code==200 and preview(top).status_code==200
    assert action(dep,'withdraw').status_code==200 and preview(top).status_code==409
    with SessionLocal() as db:
        db.get(Package,top['id']).files='{}'; db.commit()
    assert preview(top,a).status_code==409

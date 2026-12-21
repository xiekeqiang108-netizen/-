from test_v20 import client, project_and_profile
from app.components import Component
from app.db import SessionLocal


def test_component_dependency_grants_and_revocation():
    p,_=project_and_profile(); q,_=project_and_profile(); other,_=project_and_profile()
    base=lambda pid:f'/api/v75/projects/{pid}/components'
    a,b,z=base(p['id']),base(q['id']),base(other['id'])
    def create(name,source,deps=[]):
        r=client.post(a,json=dict(name=name,version='1.0.0',source=source,dependencies=deps)); assert r.status_code==200,r.text
        return r.json()
    def decision(c): return dict(approved=True,fingerprint=c['fingerprint'])
    def approve(c): assert client.post(f'{a}/{c["id"]}/approve',json=decision(c)).status_code==200
    def share(c,action='grant'): return client.post(f'{a}/{c["id"]}/{action}',json={**decision(c),'target_id':q['id']})
    def preview(c,url=b): return client.post(url+'/preview',json=dict(component_id=c['id'],fingerprint=c['fingerprint']))
    dep=create('helper','def add(a,b):\n    return a+b\n'); assert preview(dep,a).status_code==409
    approve(dep); top=create('business','from helper import add\n', [dep['id']]); approve(top)
    assert share(top).status_code==404
    assert share(dep).status_code==200; assert share(top).status_code==200
    r=preview(top); assert r.status_code==200,r.text
    assert set(r.json()['files'])=={'helper.py','business.py'} and not r.json()['executed'] and not r.json()['workspace_modified']
    assert preview(top,z).status_code==404
    assert client.get(f'{b}/{top["id"]}').status_code==404
    assert share(dep,'revoke').status_code==200; assert preview(top).status_code==404
    assert share(dep).status_code==200
    assert client.post(f'{a}/{dep["id"]}/withdraw',json=decision(dep)).status_code==200
    assert preview(top).status_code==409
    assert client.post(a,json=dict(name='helper',version='1.0.0',source='x=1')).status_code==409
    assert client.post(a,json=dict(name='con',version='1.0.0',source='x=1')).status_code==400
    assert client.post(a,json=dict(name='bad',version='1.0.0',source='def broken(')).status_code==400
    with SessionLocal() as db:
        db.get(Component,top['id']).source='x=2'; db.commit()
    assert preview(top,a).status_code==409

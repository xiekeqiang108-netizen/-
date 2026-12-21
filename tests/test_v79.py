"""Trusted synthetic integration: authorized reuse -> release -> upgrade candidate."""
import sqlite3
import subprocess
import sys
from contextlib import closing
import pytest
from test_v20 import client, project_and_profile
from app.bootstrap import initialize
from app.delivery import git
from app.release import export
from app.upgrade import plan, prepare, fingerprint


def test_reuse_release_upgrade_and_revocation(tmp_path):
    owner,_=project_and_profile(); target,_=project_and_profile()
    a=f'/api/v75/projects/{owner["id"]}/components'
    b=f'/api/v75/projects/{target["id"]}/components'
    source='def valid(title):\n    return bool(title.strip()) and len(title) <= 68\n'
    c=client.post(a,json=dict(name='listing_rules',version='1.0.0',source=source)).json()
    decision=dict(approved=True,fingerprint=c['fingerprint'])
    assert client.post(f'{a}/{c["id"]}/approve',json=decision).status_code==200
    request=dict(component_id=c['id'],fingerprint=c['fingerprint'])
    assert client.post(b+'/preview',json=request).status_code==404
    share={**decision,'target_id':target['id']}
    assert client.post(f'{a}/{c["id"]}/grant',json=share).status_code==200
    bundle=client.post(b+'/preview',json=request).json()
    assert bundle['files']=={'listing_rules.py':source} and not bundle['executed']
    root=tmp_path/'source'; root.mkdir(); initialize(root)
    # Test explicitly imports only the fixed, trusted fixture; no automatic import.
    (root/'listing_rules.py').write_text(bundle['files']['listing_rules.py'],encoding='utf-8')
    (root/'app.py').write_text('from listing_rules import valid\nassert valid("a"*68) and not valid("a"*69) and not valid(" ")\nprint("ok")\n',encoding='utf-8')
    git(root,'add','app.py','listing_rules.py'); git(root,'commit','-m','trusted listing fixture')
    package=tmp_path/'release.zip'; export(root,package,['app.py','listing_rules.py'])
    current=tmp_path/'old'; current.mkdir(); (current/'app.py').write_text('print("old")')
    database=tmp_path/'data.db'
    with closing(sqlite3.connect(database)) as db:
        db.execute('create table orders(store text,id integer,primary key(store,id))'); db.executemany('insert into orders values(?,?)',[('A',1),('B',1)]); db.commit()
    dest=tmp_path/'upgrade'; args=(current,database,package,dest,'app.py')
    approval=fingerprint(plan(*args))
    before=database.read_bytes()
    assert prepare(*args,approval)['state']=='candidate_ready'
    assert subprocess.check_output([sys.executable,'-E','-s','app.py'],cwd=dest/'candidate',timeout=10).strip()==b'ok'
    with closing(sqlite3.connect(dest/'database.db')) as db:
        assert db.execute('select * from orders order by store').fetchall()==[('A',1),('B',1)]
    assert database.read_bytes()==before and (current/'app.py').read_text()=='print("old")'
    assert client.post(f'{a}/{c["id"]}/revoke',json=share).status_code==200
    assert client.post(b+'/preview',json=request).status_code==404
    # Revocation does not erase previously exported copies.
    assert (dest/'candidate/listing_rules.py').is_file()


def test_upgrade_invalid_database_preserves_old(tmp_path):
    root=tmp_path/'source'; root.mkdir(); initialize(root)
    package=tmp_path/'release.zip'; export(root,package,['app.py'])
    current=tmp_path/'old'; current.mkdir(); (current/'app.py').write_text('print("old")')
    database=tmp_path/'bad.db'; database.write_bytes(b'not a sqlite database')
    dest=tmp_path/'upgrade'; args=(current,database,package,dest,'app.py')
    with pytest.raises(sqlite3.DatabaseError): prepare(*args,fingerprint(plan(*args)))
    import json
    assert json.loads((dest/'record.json').read_text())['state']=='failed'
    assert database.read_bytes()==b'not a sqlite database' and not (dest/'candidate').exists()
    assert (current/'app.py').read_text()=='print("old")'

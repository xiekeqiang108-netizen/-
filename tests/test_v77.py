import sqlite3, hashlib, json
import pytest
from app.bootstrap import initialize
from app.release import export
from app.upgrade import plan, prepare, fingerprint


def test_upgrade_candidate(tmp_path):
    current=tmp_path/'old'; current.mkdir(); (current/'app.py').write_text('print("old")')
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    package=tmp_path/'new.zip'; export(root,package,['app.py'])
    db=tmp_path/'orders.db'
    conn=sqlite3.connect(db); conn.execute('create table orders(id integer)'); conn.execute('insert into orders values(42)'); conn.commit(); conn.close()
    dest=tmp_path/'upgrade'; args=(current,db,package,dest,'app.py')
    approved=fingerprint(plan(*args))
    (current/'app.py').write_text('print("changed")')
    with pytest.raises(ValueError,match='Approval mismatch'): prepare(*args,approved)
    assert not dest.exists()
    approved=fingerprint(plan(*args)); original=db.read_bytes()
    result=prepare(*args,approved)
    assert result['state']=='candidate_ready' and not result['active_modified']
    assert db.read_bytes()==original and (current/'app.py').read_text()=='print("changed")'
    conn=sqlite3.connect(dest/'database.db'); assert conn.execute('select * from orders').fetchall()==[(42,)]; conn.close()
    assert (dest/'candidate/app.py').is_file()
    assert json.loads((dest/'record.json').read_text())['state']=='candidate_ready'
    with pytest.raises(ValueError): prepare(*args,approved)
    with pytest.raises(ValueError): plan(current,db,package,current/'nested','app.py')

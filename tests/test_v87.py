import sqlite3
from contextlib import closing
import pytest
from app.bootstrap import initialize
from app.release import export
from app import upgrade, upgrade_recovery as recovery


def test_recovery_copy(tmp_path):
    old=tmp_path/'old'; old.mkdir(); (old/'app.py').write_text('print("old")')
    source=tmp_path/'source'; source.mkdir(); initialize(source)
    package=tmp_path/'release.zip'; export(source,package,['app.py'])
    db=tmp_path/'orders.db'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('create table orders(id integer)'); conn.execute('insert into orders values(42)'); conn.commit()
    candidate=tmp_path/'upgrade'; args=(old,db,package,candidate,'app.py')
    upgrade.prepare(*args,upgrade.fingerprint(upgrade.plan(*args)))
    dest=tmp_path/'recovery'; token=recovery.fingerprint(recovery.plan(candidate,dest))
    candidate_script=candidate/'candidate/app.py'
    original_script=candidate_script.read_bytes()
    candidate_script.write_text('print("modified")')
    with pytest.raises(ValueError,match='Prepared artifacts mismatch'): recovery.prepare(candidate,dest,token)
    assert not dest.exists()
    with pytest.raises(ValueError,match='Prepared artifacts mismatch'): recovery.plan(candidate,dest)
    candidate_script.write_bytes(original_script)
    token=recovery.fingerprint(recovery.plan(candidate,dest))
    original=db.read_bytes()
    assert recovery.prepare(candidate,dest,token)['state']=='recovery_ready'
    assert recovery.verify(dest,token)['verified']
    assert db.read_bytes()==original and (old/'app.py').read_text()=='print("old")'
    with closing(sqlite3.connect(dest/'database.db')) as conn:
        assert conn.execute('select * from orders').fetchall()==[(42,)]
    (dest/'code/app.py').write_text('tampered')
    with pytest.raises(ValueError,match='Recovery copy mismatch'): recovery.verify(dest,token)

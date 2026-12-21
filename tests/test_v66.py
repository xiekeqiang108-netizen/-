import json
import sqlite3
from contextlib import closing
import pytest
from app.bootstrap import initialize
from app.delivery import git
from app.version_checkpoint import create
from app.rollback import plan, fingerprint, prepare

@pytest.mark.parametrize('tamper', [False, True])
def test_rollback_candidate(tmp_path, tamper):
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    db=tmp_path/'business.db'
    with closing(sqlite3.connect(db)) as c:
        c.execute('create table orders(id integer)'); c.execute('insert into orders values(1)'); c.commit()
    cp=tmp_path/'old'; create(root,db,cp)
    (root/'app.py').write_text('print("new")\n'); git(root,'add','app.py'); git(root,'commit','-m','upgrade')
    with closing(sqlite3.connect(db)) as c:
        c.execute('insert into orders values(2)'); c.commit()
    if tamper: (cp/'database.db').write_bytes(b'bad')
    approval=fingerprint(plan(root,db,cp)); dest=tmp_path/'rollback'
    with pytest.raises(ValueError,match='Approval'): prepare(root,db,cp,dest,'wrong')
    assert not dest.exists()
    if tamper:
        with pytest.raises(ValueError,match='fingerprint'): prepare(root,db,cp,dest,approval)
    else:
        assert prepare(root,db,cp,dest,approval)['state']=='candidate_ready'
        with closing(sqlite3.connect(dest/'candidate'/'database.db')) as c: assert c.execute('select * from orders').fetchall()==[(1,)]
    assert json.loads((dest/'record.json').read_text())['state']==('failed' if tamper else 'candidate_ready')
    assert (dest/'safety_checkpoint'/'checkpoint.json').exists()
    assert (root/'app.py').read_text()=='print("new")\n'
    with closing(sqlite3.connect(db)) as c: assert c.execute('select * from orders').fetchall()==[(1,),(2,)]

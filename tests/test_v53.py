import sqlite3
from contextlib import closing
import pytest
from app.bootstrap import initialize
from app.delivery import git
from app.version_checkpoint import create, rehearse


def test_paired_checkpoint(tmp_path):
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    db=tmp_path/'business.db'
    with closing(sqlite3.connect(db)) as c:
        c.execute('create table orders (id integer)'); c.execute('insert into orders values (1)'); c.commit()
    cp=tmp_path/'checkpoint'; record=create(root,db,cp)
    (root/'app.py').write_text('print("new")\n'); git(root,'add','app.py'); git(root,'commit','-m','upgrade')
    with closing(sqlite3.connect(db)) as c:
        c.execute('insert into orders values (2)'); c.commit()
    trial=tmp_path/'trial'; assert rehearse(cp,trial)['commit']==record['commit']
    assert (trial/'code'/'app.py').read_text() != (root/'app.py').read_text()
    with closing(sqlite3.connect(trial/'database.db')) as c: assert c.execute('select * from orders').fetchall()==[(1,)]
    with closing(sqlite3.connect(db)) as c: assert c.execute('select * from orders').fetchall()==[(1,),(2,)]
    with pytest.raises(FileExistsError): rehearse(cp,trial)
    (cp/'database.db').write_bytes(b'tampered')
    with pytest.raises(ValueError,match='fingerprint'): rehearse(cp,tmp_path/'bad')


def test_dirty_checkpoint(tmp_path):
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    db=tmp_path/'business.db'; db.touch()
    (root/'app.py').write_text('changed')
    with pytest.raises(ValueError,match='clean'): create(root,db,tmp_path/'checkpoint')

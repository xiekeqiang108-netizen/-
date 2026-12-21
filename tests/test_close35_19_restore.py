import sqlite3
import pytest
from app.db_restore19 import rehearse


def make(p):
    with sqlite3.connect(p) as c:
        c.executescript('CREATE TABLE parent(id INTEGER PRIMARY KEY); CREATE TABLE child(id INTEGER REFERENCES parent(id), payload BLOB); INSERT INTO parent VALUES(1); INSERT INTO child VALUES(1, X\'00FF\');')
    return p


def test_restore(tmp_path):
    p=make(tmp_path/'source.db'); old=p.read_bytes()
    r=rehearse(p)
    assert r['restore_verified'] and not r['production_applied'] and r['tables']==2
    assert p.read_bytes()==old

@pytest.mark.parametrize('suffix',['-wal','-shm','-journal'])
def test_sidecars(tmp_path,suffix):
    p=make(tmp_path/'source.db'); (tmp_path/('source.db'+suffix)).touch()
    with pytest.raises(ValueError,match='sidecars'): rehearse(p)


def test_orphan(tmp_path):
    p=make(tmp_path/'source.db')
    with sqlite3.connect(p) as c: c.execute('INSERT INTO child VALUES(2,NULL)')
    with pytest.raises(ValueError,match='Foreign key'): rehearse(p)


def test_corrupt(tmp_path):
    p=tmp_path/'source.db'; p.write_bytes(b'not sqlite')
    with pytest.raises(sqlite3.DatabaseError): rehearse(p)


def test_missing(tmp_path):
    with pytest.raises(ValueError): rehearse(tmp_path/'missing.db')

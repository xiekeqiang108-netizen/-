import sqlite3
from app.symbol_incremental import incremental_index
from app.symbol_index import index_archive
from test_project_inspection import archive


def test_changes(tmp_path):
    db=tmp_path/'cache.db'
    a=archive([('a.py','def f(): pass'),('b.py','def g(): pass')])
    assert incremental_index(db,'p',a)==(index_archive(a),{'hits':0,'parsed':2})
    b=archive([('renamed.py','def f(): pass'),('c.py','def h(): pass')])
    assert incremental_index(db,'p',b)==(index_archive(b),{'hits':1,'parsed':1})
    assert incremental_index(db,'other',b)[1]['hits']==0


def test_corruption(tmp_path):
    db=tmp_path/'cache.db'; raw=archive([('a.py','def f(): pass')])
    incremental_index(db,'p',raw)
    with sqlite3.connect(db) as c: c.execute("UPDATE symbol_file_cache SET payload=x'00'")
    assert incremental_index(db,'p',raw)==(index_archive(raw),{'hits':0,'parsed':1})


def test_database_corruption_fallback(tmp_path):
    db=tmp_path/'cache.db'; db.write_bytes(b'not a database')
    raw=archive([('a.py','def f(): pass')])
    assert incremental_index(db,'p',raw)==(index_archive(raw),{'hits':0,'parsed':1,'cache_unavailable':True})
    assert db.read_bytes()==b'not a database'


def test_thousand_files(tmp_path):
    db=tmp_path/'cache.db'
    files=[(f'f{i}.py',f'def f{i}(): return {i}') for i in range(1000)]
    raw=archive(files)
    assert incremental_index(db,'p',raw)[1]=={'hits':0,'parsed':1000}
    files[0]=('f0.py','def f0(): return 9999')
    raw=archive(files)
    assert incremental_index(db,'p',raw)==(index_archive(raw),{'hits':999,'parsed':1})

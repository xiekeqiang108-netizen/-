import pytest
from app.symbol_store import cached_index
from test_project_inspection import archive


def test_persistence_and_isolation(tmp_path):
    db = tmp_path / 'index.db'
    raw = archive([('a.py','def f(): pass')])
    a, hit = cached_index(db,'one',raw)
    assert not hit
    assert cached_index(db,'one',raw) == (a,True)
    assert cached_index(db,'two',raw) == (a,False)
    b, hit = cached_index(db,'one',archive([('a.py','def g(): pass')]))
    assert not hit and a != b


def test_invalid_project(tmp_path):
    with pytest.raises(ValueError):
        cached_index(tmp_path/'db','../bad',b'x')

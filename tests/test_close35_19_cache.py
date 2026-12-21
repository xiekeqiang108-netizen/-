import pytest
from app.batch_review import inspect
from app.parse_cache import ImportCache
from test_project_inspection import archive


def test_reuse_and_relink():
    cache = ImportCache()
    a = archive([('a.py','import b'), ('b.py','x=1')])
    b = archive([('a.py','import b'), ('c.py','x=1')])
    assert inspect(a, import_cache=cache) == inspect(a)
    assert inspect(b, import_cache=cache) == inspect(b)
    assert cache.hits == 1
    assert cache.misses == 3


def test_changed_content():
    cache = ImportCache()
    for code in ('import b','import c'):
        raw = archive([('a.py',code),('b.py','x=1'),('c.py','x=2')])
        assert inspect(raw, import_cache=cache) == inspect(raw)
    assert cache.hits == 2


def test_path_relative():
    cache = ImportCache()
    raw = archive([('p/a.py','from . import b'),('q/a.py','from . import b'),('p/b.py','x=1'),('q/b.py','x=1')])
    assert inspect(raw, import_cache=cache) == inspect(raw)
    assert cache.misses == 4


def test_eviction():
    cache = ImportCache(max_entries=1)
    raw = archive([('a.py','import b'),('b.py','x=1')])
    inspect(raw, import_cache=cache)
    assert cache.stats()['entries'] == 1
    inspect(raw, import_cache=cache)
    assert cache.hits == 0


def test_invalid_not_cached():
    cache = ImportCache()
    raw = archive([('a.py','def :')])
    assert inspect(raw, import_cache=cache) == inspect(raw)
    assert cache.stats()['entries'] == 0


def test_byte_limit():
    cache = ImportCache(max_bytes=1)
    raw = archive([('a.py','import b')])
    inspect(raw, import_cache=cache)
    assert cache.bytes == 0


@pytest.mark.parametrize('limit',[0,6001])
def test_invalid_limits(limit):
    with pytest.raises(ValueError):
        ImportCache(max_entries=limit)

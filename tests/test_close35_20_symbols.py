import pytest
from app.symbol_index import index_archive
from test_project_inspection import archive


def test_nested_and_calls():
    r = index_archive(archive([('a.py', 'class A:\n async def f(self):\n  return self.g()\n')]))
    assert [s['name'] for s in r['files'][0]['symbols']] == ['A','A.f']
    assert r['files'][0]['calls'] == [{'scope':'A.f','name':'g','line':3,'resolved':False}]
    assert not r['execution_allowed']


def test_no_execution(tmp_path):
    p = tmp_path/'out'
    index_archive(archive([('a.py', f'open({str(p)!r}, "w").write("x")')]))
    assert not p.exists()


def test_skips():
    r = index_archive(archive([('a.py','def :'),('b.py','password="mysecretvalue123"'),('data/c.py','pass'),('d.js','x()')]))
    assert r['partial'] and not r['files']
    assert len(r['skipped']) == 3 and 'mysecretvalue123' not in str(r)


def test_unsafe():
    with pytest.raises(ValueError):
        index_archive(archive([('../a.py','pass')]))


def test_budget():
    r = index_archive(archive([('a.py','f()\n'*20001),('b.py','g()')]))
    assert r['partial'] and len(r['files'][0]['calls']) == 20000
    assert r['skipped'][0]['reason'] == 'budget'


def test_unsupported_language_is_partial():
    r = index_archive(archive([('a.js','f()')]))
    assert r['partial'] and r['unsupported_source_files'] == 1

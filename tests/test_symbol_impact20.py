import pytest
from app.symbol_impact import analyze
from app.symbol_index import index_archive
from test_project_inspection import archive


def test_transitive():
    r = index_archive(archive([('a.py','def f(): pass'),('b.py','def g(): f()'),('test_b.py','def test_g(): g()')]))
    result = analyze(r,'a.py','f',1)
    assert [x['distance'] for x in result['affected_sites']] == [1,2]
    assert result['test_candidates'] == ['test_b.py']
    assert result['partial'] and result['requires_full_regression'] and not result['execution_allowed']


def test_cycle():
    r = index_archive(archive([('a.py','def f(): g()\ndef g(): f()')]))
    assert len(analyze(r,'a.py','f',1)['affected_sites']) == 2


def test_missing():
    with pytest.raises(ValueError):
        analyze({'files': []},'a.py','f',1)


def test_ambiguous_not_dropped():
    r = index_archive(archive([('a.py','def f(): pass'),('b.py','def f(): pass'),('c.py','f()')]))
    assert analyze(r,'a.py','f',1)['affected_sites'][0]['path'] == 'c.py'

import pytest
from app.symbol_context import select_context
from app.symbol_index import index_archive
from test_project_inspection import archive


def report():
    return index_archive(archive([('z.py','def f(): pass'),('b.py','def g(): f()'),('a.py','def h(): g()'),('test_a.py','def test_h(): h()')]))


def test_distance_priority():
    r = select_context(report(),'z.py','f',1)
    assert [s['path'] for s in r['candidate_sites']] == ['b.py','a.py','test_a.py']
    assert r['test_candidates'] == ['test_a.py']
    assert r['partial'] and r['requires_full_regression'] and not r['execution_allowed'] and not r['source_included']


def test_limit():
    r = select_context(report(),'z.py','f',1,limit=1)
    assert r['truncated'] and r['candidate_count'] == 3 and len(r['candidate_sites']) == 1

@pytest.mark.parametrize('limit',[0,201,True])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        select_context(report(),'z.py','f',1,limit=limit)

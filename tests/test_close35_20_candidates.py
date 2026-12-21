from app.symbol_candidates import attach_candidates
from app.symbol_index import index_archive
from test_project_inspection import archive


def scan(items):
    return attach_candidates(index_archive(archive(items)))


def test_cross_file():
    r = scan([('a.py','f()'),('b.py','def f(): pass')])
    c = r['files'][0]['calls'][0]
    assert c['candidate_status'] == 'unique'
    assert c['candidates'][0]['path'] == 'b.py'
    assert not c['resolved'] and r['requires_full_regression']


def test_ambiguity_bounded():
    r = scan([('a.py','f()')] + [(f'b{i}.py','def f(): pass') for i in range(8)])
    c = r['files'][0]['calls'][0]
    assert c['candidate_status'] == 'ambiguous' and c['candidate_count'] == 8
    assert len(c['candidates']) == 5


def test_unknown_and_partial():
    r = scan([('a.py','external()'),('b.js','external()')])
    assert r['partial'] and r['candidate_summary']['unknown'] == 1
    assert not r['runtime_resolution'] and not r['execution_allowed']


def test_attribute_is_not_resolution():
    r = scan([('a.py','obj.f()\ndef f(): pass')])
    assert not r['files'][0]['calls'][0]['resolved']

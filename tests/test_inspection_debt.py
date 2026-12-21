from test_project_inspection import archive
from app.project_inspection import inspect_archive


def codes(src):
    r=inspect_archive(archive([('pkg/main.py',src)]))
    return {(f['code'],f['line']) for f in r['findings']},r


def test_actual_debt_markers():
    found,r=codes('''# TODO: private detail
value = "FIXME inside string"
def unfinished():
    """docstring"""
    pass
def missing():
    raise NotImplementedError("private detail")
def stub(): ...
''')
    assert {('TODO_COMMENT_REVIEW',1),('EMPTY_FUNCTION_REVIEW',3),('NOT_IMPLEMENTED_REVIEW',7),('EMPTY_FUNCTION_REVIEW',8)} <= found
    assert ('TODO_COMMENT_REVIEW',2) not in found
    assert 'private detail' not in str(r)


def test_abstract_and_overload_not_empty_candidates():
    found,_=codes('''from abc import abstractmethod
from typing import overload
class Base:
    @abstractmethod
    def run(self): pass
@overload
def f(x): ...
def f(x): return x
''')
    assert not any(c=='EMPTY_FUNCTION_REVIEW' for c,_ in found)


def test_empty_test_and_conditional_exception():
    r=inspect_archive(archive([('tests/test_main.py','def test_empty(): pass\ndef test_conditional():\n    if False: raise NotImplementedError\n')]))
    assert {('EMPTY_TEST_REVIEW',1),('NOT_IMPLEMENTED_REVIEW',3)} <= {(x['code'],x['line']) for x in r['findings']}


def test_findings_budget_including_non_python(monkeypatch):
    import app.project_inspection as m
    import pytest
    monkeypatch.setattr(m,'MAX_FINDINGS',2,raising=False)
    with pytest.raises(ValueError):
        inspect_archive(archive([('.env','a'),('secret.txt','b'),('credential.txt','c'),('main.py','x=1')]))

import pytest
from app.project_graph import summarize
from app import resources
from app.batch_review import inspect
from test_project_inspection import archive


def test_dependency_index():
    result = inspect(archive([('a.py','import b'),('b.py','x=1'),('test_a.py','import a')]))
    index = result['dependency_index']
    assert index['edges'] == [['a.py','b.py'],['test_a.py','a.py']]
    assert index['most_referenced'][0]['direct_dependents'] == 1
    assert not index['execution_allowed']
    assert not index['partial']


def test_partial_index():
    assert summarize({'a':set()}, {'a':'partial'})['partial']

@pytest.mark.parametrize('value',[float('nan'),float('inf'),-1,101,True,None,'10'])
def test_invalid_cpu(value):
    assert resources.assess({'cpu_percent':value,'memory_available_bytes':10**10,'disk_free_bytes':10**10},'office') == ['resource_probe_failed']

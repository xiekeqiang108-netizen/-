from copy import deepcopy
from scripts.check_api19 import compare


def sample(name='A'):
    return {'paths': {'/x': {'get': {'schema': {'$ref': '#/components/schemas/'+name}}}}, 'components': {'schemas': {name: {'type':'object','properties': {'next': {'$ref':'#/components/schemas/'+name}, 'value': {'type':'string'}}}}}}


def test_rename_recursive():
    r=compare(sample(),sample('B'))
    assert r['structural_match'] and not r['exact'] and r['renames']=={'A':'B'}


def test_changed_type():
    b=sample('B'); b['components']['schemas']['B']['properties']['value']['type']='integer'
    assert not compare(sample(),b)['structural_match']


def test_missing_path():
    b=sample(); b['paths']={}
    assert not compare(sample(),b)['structural_match']


def test_unresolved_reference():
    b=sample(); b['components']['schemas']={}
    assert not compare(sample(),b)['structural_match']


def test_extra_schema():
    b=sample(); b['components']['schemas']['B']={'type':'string'}
    assert not compare(sample(),b)['structural_match']


def test_exact():
    a=sample(); assert compare(a,deepcopy(a))['exact']

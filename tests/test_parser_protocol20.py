import pytest
from app.parser_gateway import worker_environment, validate_result


def test_env(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','secret')
    monkeypatch.setenv('PYTHONPATH','bad')
    monkeypatch.setenv('TEMP','safe')
    monkeypatch.setenv('USERPROFILE','profile')
    env=worker_environment()
    assert env['TEMP']=='safe' and env['USERPROFILE']=='profile'
    assert 'OPENAI_API_KEY' not in env and 'PYTHONPATH' not in env


def test_protocol():
    result=validate_result({'parser':'jedi','targets':[{'path':'a.py','name':'f','line':1,'secret':'x'}],'execution_allowed':True})
    assert result['schema_version']==1 and not result['execution_allowed']
    assert 'secret' not in result['targets'][0]


@pytest.mark.parametrize('path',['../a.py','/a.py','C:/a.py','a\\b.py'])
def test_bad_path(path):
    with pytest.raises(RuntimeError):
        validate_result({'parser':'jedi','targets':[{'path':path,'name':'f','line':1}]})


def test_bad_count():
    with pytest.raises(RuntimeError):
        validate_result({'parser':'jedi','targets':[{}]*21})

import pytest
from app.symbol_workflow import analyze_project
from test_project_inspection import archive


def test_workflow(tmp_path):
    raw=archive([('a.py','def f(): pass'),('b.py','def g(): f()')])
    target=dict(path='a.py',name='f',line=1)
    plain=analyze_project(raw,target=target)
    args=dict(cache_db=tmp_path/'cache.db',project='p',target=target)
    first=analyze_project(raw,**args)
    second=analyze_project(raw,**args)
    assert first['index']==second['index']==plain['index']
    assert first['context']==second['context']==plain['context']
    assert second['cache']=={'hits':2,'parsed':0}
    assert not second['execution_allowed'] and second['requires_full_regression']


def test_invalid(tmp_path):
    raw=archive([('a.py','def f(): pass')])
    with pytest.raises(ValueError): analyze_project(raw,cache_db=tmp_path/'x')
    with pytest.raises(ValueError): analyze_project(raw,target={})
    with pytest.raises(ValueError): analyze_project(raw,limit=True)

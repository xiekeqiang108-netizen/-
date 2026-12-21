import pytest
pytest.importorskip('jedi')
from app.jedi_preview import locate


def test_alias(tmp_path):
    (tmp_path/'helper.py').write_text('def work():\n    pass\n')
    (tmp_path/'main.py').write_text('from helper import work as run\nrun()\n')
    result = locate(tmp_path, 'main.py', 2, 1)
    assert result['targets'] == [{'path':'helper.py','name':'work','line':1}]
    assert not result['execution_allowed']


def test_outside(tmp_path):
    root=tmp_path/'root'; root.mkdir()
    (tmp_path/'outside.py').write_text('x=1')
    with pytest.raises(ValueError): locate(root,'../outside.py',1,0)


def test_unknown(tmp_path):
    (tmp_path/'main.py').write_text('unknown_xyz()\n')
    assert locate(tmp_path,'main.py',1,2)['targets']==[]

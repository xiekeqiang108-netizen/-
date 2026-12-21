import pytest
from app.preflight_zh import translate, BLOCKERS


def report(**kw):
    return dict(checks={'dependencies': []}, blockers=[], warnings=[], preflight_ok=True) | kw


def test_ready_not_production():
    result = translate(report())
    assert result['环境检查通过'] and not result['生产验收通过']


@pytest.mark.parametrize('code', list(BLOCKERS))
def test_blockers(code):
    result = translate(report(blockers=[code]))
    assert not result['环境检查通过'] and result['阻塞问题'] == [BLOCKERS[code]]


def test_unknown_blocker():
    assert not translate(report(blockers=['unknown']))['环境检查通过']


def test_missing_dep():
    result = translate(report(checks={'dependencies':[{'name':'ruff','status':'missing'}]}))
    assert not result['环境检查通过'] and result['异常依赖'][0]['name']=='ruff'


@pytest.mark.parametrize('bad',[None, {}, report(blockers='bad'), report(checks={'dependencies':[None]})])
def test_invalid(bad):
    with pytest.raises(ValueError): translate(bad)

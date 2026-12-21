import pytest
from app.model_gateway import parse_usage


@pytest.mark.parametrize('p,c,t', [
    (1, 2, 4), (1, 2, None), (0, 1, True), (True, 1, 2),
    (-1, 2, 1), (1, 2.0, 3), (2**63-1, 1, 2**63),
])
def test_unknown_usage(p, c, t):
    assert parse_usage(dict(prompt_tokens=p, completion_tokens=c, total_tokens=t)) == ('usage_unknown', 0, 0)


@pytest.mark.parametrize('extra', [{}, {'total_tokens': 5}, {'total_tokens': 5, 'cached_tokens': 1}])
def test_valid_usage(extra):
    assert parse_usage(dict(prompt_tokens=3, completion_tokens=2, **extra)) == ('success', 3, 2)

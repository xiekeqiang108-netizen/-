import pytest
from app import paired_scoring as score, paired_workspace as pair
from test_paired_workspace import fixture


def test_independent_score(tmp_path):
    p,h,s=fixture(tmp_path); w=tmp_path/'pair'; token=pair.preview(p,h,s)['fingerprint'];pair.prepare(p,h,s,w,token)
    r=score.score_pair(p,h,s,w,token)
    assert r['arms']['A']['test_passed'] < 7
    assert r['arms']['B']['test_passed']==7
    assert not r['whole_program_verified'] and not r['production_ready']
    assert r['arms']['A']['source_sha256']!=r['arms']['B']['source_sha256']
    (w/'B/calc.py').write_text('def net(x,y): return 0')
    with pytest.raises(ValueError): score.score_pair(p,h,s,w,token)

@pytest.mark.parametrize('source',[b'import os\ndef net(x,y): return x-y',b'def net(x,y): return __import__("os")',b'def net(x,y=1): return x-y',b'def net(x,y): return x*y',b'def net(x,y): return x-y\nnet(1,2)'])
def test_reject_unsupported(source):
    assert score.score_source(source)['candidate_status']=='rejected'

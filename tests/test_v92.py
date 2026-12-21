import json
import subprocess
import sys
from pathlib import Path
import pytest
from examples.listing_ai.listing import validate


def sample():
    listing = dict(title='Round cushion', bullets=['Soft fabric', 'Round shape', 'Hidden zipper', 'Plain back', 'Indoor seating'], description='Round cushion. Soft fabric.', search_terms='round cushion;soft fabric')
    phrases = [listing['title'], *listing['bullets'], 'Round cushion.', 'Soft fabric.']
    return dict(approved_phrases=phrases, core_keywords=['cushion'], blocked_terms=['OtherBrand']), listing


@pytest.mark.parametrize('field,limit', [('title',68), ('bullets',90)])
def test_length_boundaries(field,limit):
    product, listing = sample()
    for n in (limit,limit+1):
        text = 'cushion ' + 'x'*(n-8)
        product['approved_phrases'].append(text)
        if field == 'title': listing[field]=text
        else: listing[field][0]=text
        assert validate(product,listing)['valid'] == (n==limit)


def test_fact_keyword_and_brand_gate():
    product, listing = sample()
    assert validate(product,listing)['valid']
    listing['bullets'][0]='Waterproof OtherBrand'
    result=validate(product,listing)
    assert not result['valid'] and not result['publish_allowed']
    assert any('blocked term' in e for e in result['errors'])
    assert any('unconfirmed phrase' in e for e in result['errors'])
    product,listing=sample(); product['core_keywords'].append('outdoor')
    assert not validate(product,listing)['valid']
    listing['bullets'][0]=' '
    assert not validate(product,listing)['valid']


def test_independent_cli(tmp_path):
    product,listing=sample()
    src=Path(__file__).resolve().parents[1]/'examples/listing_ai/listing.py'
    standalone=tmp_path/'listing.py'; standalone.write_bytes(src.read_bytes())
    inp=tmp_path/'input.json'; inp.write_text(json.dumps(dict(product=product,listing=listing)))
    run=subprocess.run([sys.executable,'-I',str(standalone),str(inp)],cwd=tmp_path,capture_output=True,text=True,timeout=10)
    assert run.returncode==0,run.stdout+run.stderr
    result=json.loads(run.stdout)['validation']
    assert result['valid'] and result['requires_human_review'] and not result['publish_allowed']

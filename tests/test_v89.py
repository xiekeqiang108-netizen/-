import json
import sqlite3
import pytest
from scripts.soak_probe import run


def test_synthetic_soak(tmp_path):
    out=tmp_path/'probe'
    result=run(out,.25,3,.05)
    assert result['status']=='passed' and not result['production_ready']
    assert result['rounds']>=1 and result['rows']==3*result['rounds']
    assert json.loads((out/'report.json').read_text())==result
    samples=[json.loads(s) for s in (out/'samples.jsonl').read_text().splitlines()]
    assert len(samples)==result['rounds'] and all(s['rss_bytes']>0 for s in samples)
    with sqlite3.connect(out/'synthetic.db') as db:
        assert db.execute('SELECT count(*) FROM orders').fetchone()[0]==result['rows']
    with pytest.raises(FileExistsError): run(out,.1)


def test_probe_bounds(tmp_path):
    for seconds,workers,interval in [(0,1,1),(86401,1,1),(1,9,1),(1,1,0),(float('nan'),1,1)]:
        with pytest.raises(ValueError): run(tmp_path/'unused',seconds,workers,interval)
    assert not (tmp_path/'unused').exists()

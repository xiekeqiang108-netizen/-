import sqlite3
from scripts import acceptance_probe as probe


def test_read_only_environment(tmp_path, monkeypatch):
    (tmp_path/'data').mkdir()
    path=tmp_path/'data'/'udf.db'
    with sqlite3.connect(path) as db: db.execute('create table sample(id integer)')
    before=path.read_bytes()
    monkeypatch.setattr(probe,'command',lambda *a,**k:False)
    report=probe.inspect(tmp_path)
    assert report['checks']['database']=='ok'
    assert report['checks']['docker_engine']=='not_requested'
    assert report['checks']['local_model_catalog']=='not_requested'
    assert report['production_ready'] is False
    assert path.read_bytes()==before
    path.write_bytes(b'bad database')
    assert probe.database(path)=='failed'


def test_model_endpoint_restriction(monkeypatch):
    def denied(*a,**k): raise AssertionError('network must not be called')
    monkeypatch.setattr(probe.http.client,'HTTPConnection',denied)
    for url in ('https://example.com/v1','http://localhost/v1','http://127.0.0.1/v1?token=x','http://user:pass@127.0.0.1/v1','http://127.0.0.1/other'):
        assert probe.model_probe(url)=='rejected'

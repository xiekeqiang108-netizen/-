from app.symbol_workflow import analyze_project
from test_project_inspection import archive


def test_alias_chain_cache(tmp_path):
    raw=archive([('price.py','def total(): pass'),('cart.py','from .price import total as cost\ndef show(): cost()'),('test_cart.py','from cart import show as run\ndef test_ok(): run()')])
    args=dict(target=dict(path='price.py',name='total',line=1),project='demo',cache_db=tmp_path/'index.db')
    a=analyze_project(raw,**args)
    b=analyze_project(raw,**args)
    assert a['context']==b['context'] and b['cache']['hits']==3
    assert [(s['distance'],s['basis']) for s in a['context']['candidate_sites']]==[(1,'import_alias'),(2,'import_alias')]
    assert a['context']['test_candidates']==['test_cart.py']


def test_alias_file_scope():
    raw=archive([('a.py','def f(): pass'),('b.py','from a import f as run\nrun()'),('c.py','run()')])
    c=analyze_project(raw,target=dict(path='a.py',name='f',line=1))['context']
    assert [s['path'] for s in c['candidate_sites']]==['b.py']


def test_combined(tmp_path):
    from scripts.verify_combined import verify
    import json
    (tmp_path/'BUILD_INFO.json').write_text('{"build":"demo"}')
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/test_one.py').write_text('def test_ok(): pass')
    out=tmp_path/'evidence'
    out.mkdir()
    assert verify(tmp_path,out)
    summary=json.loads((out/'summary.json').read_text())
    assert summary['whole']['passed']==summary['groups']['passed']==1


def test_inventory_drift_is_not_success(tmp_path,monkeypatch):
    from scripts import verify_combined as v
    (tmp_path/'BUILD_INFO.json').write_text('{"build":"demo"}')
    def fake(root,path,**kwargs):
        path.mkdir()
        (path/'collection.log').write_text('tests/test_a.py::test_'+path.name)
        (path/'report.json').write_text('{}')
        return dict(status='passed',collected=1,passed=1,skipped=0,discovery=dict(cleanup_confirmed=True),
                    batches=[dict(cleanup_confirmed=True)])
    monkeypatch.setattr(v,'execute',fake)
    assert not v.verify(tmp_path,tmp_path)

from local_http import TestClient
from app.main import app
from app import symbol_web
from test_import_issues import imported
from test_v20 import client


def route(pid):
    return f'/api/project-inspection/projects/{pid}/symbol-analysis'


def test_owner_and_input():
    url = route(imported())
    for headers in ({}, {'Authorization':'Basic bWVtYmVyOnRlc3Q='}):
        assert TestClient(app, headers=headers).post(url,json={}).status_code == 401
    for data in ({'cache_db':'a'}, {'project':'b'}, {'limit':True}, {'limit':101}):
        assert client.post(url,json=data).status_code == 422
    assert client.post(route(999999999),json={}).status_code == 404


def test_isolation_and_target(tmp_path, monkeypatch):
    monkeypatch.setattr(symbol_web,'DATA_DIR',tmp_path)
    a,b = route(imported()),route(imported())
    r = client.post(a,json={})
    assert r.headers['cache-control']=='no-store'
    x = r.json()
    assert x['cache']['parsed']==1 and x['definitions']==[dict(path='main.py',name='todo',line=1)]
    q = dict(target=x['definitions'][0],snapshot=x['snapshot'])
    assert client.post(b,json=q).status_code==409
    assert client.post(b,json={}).json()['cache']['hits']==0
    assert len(list(tmp_path.rglob('*.sqlite')))==2
    y = client.post(a,json=q).json()
    assert y['cache']['hits']==1 and not y['context']['source_included']
    assert not y['execution_allowed'] and y['requires_full_regression']
    assert client.post(a,json=dict(target=q['target'])).status_code==409
    q['target']['line']=2
    assert client.post(a,json=q).status_code==422


def test_cache_alias(tmp_path,monkeypatch):
    monkeypatch.setattr(symbol_web,'DATA_DIR',tmp_path)
    p = imported()
    other = tmp_path/'other'
    other.write_bytes(b'untouched')
    symbol_web.cache_path(p).hardlink_to(other)
    assert client.post(route(p),json={}).json()['cache'] is None
    assert other.read_bytes()==b'untouched'


def test_busy():
    url = route(imported())
    with symbol_web._slot:
        assert client.post(url,json={}).status_code==429


def test_registered_cross_file_analysis():
    from uuid import uuid4
    from test_project_import import archive, upload
    from app.project_import import read_baseline
    slug = 'calls-' + uuid4().hex[:10]
    raw = archive([('price.py','def total(): return 4\n'),
                   ('cart.py','from price import total\ndef show(): return total()\n'),
                   ('test_cart.py','from cart import show\ndef test_show(): assert show()==4\n')])
    pre = upload('import-preview',raw,slug).json()
    pid = upload('register',raw,slug,pre['approval_fingerprint']).json()['project_id']
    before = read_baseline(pid)[1]
    data = client.post(route(pid),json={}).json()
    target = next(d for d in data['definitions'] if d['name']=='total')
    out = client.post(route(pid),json={'target':target,'snapshot':data['snapshot']}).json()
    assert [(s['path'],s['distance']) for s in out['context']['candidate_sites']] == [
        ('cart.py',1),('test_cart.py',2)]
    assert out['context']['test_candidates']==['test_cart.py']
    assert read_baseline(pid)[1]==before

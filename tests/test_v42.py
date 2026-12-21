import os
import pytest
from app.bootstrap import initialize
from app.delivery import deliver, clean, git
from app.quality import manifest,digest
from test_v25 import workspace

def test_bootstrap(tmp_path):
    r=tmp_path/'fresh'; r.mkdir(); (r/'README.md').write_text('original')
    result=initialize(r)
    assert result['commit']==clean(r) and 'tests/test_smoke.py' in result['files']
    with pytest.raises(ValueError): initialize(r)
    assert (r/'README.md').read_text()=='original'

@pytest.mark.parametrize('name',['tests/test_new.py','CON.py','a/.hidden.py','APP.py'])
def test_unsafe_add(workspace,name):
    if os.name=='nt' and name in {'CON.py','APP.py'}:
        pytest.skip('Windows 设备命名空间/大小写不敏感文件系统无法构造该暂存文件')
    r,s,j=workspace; p=s/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_text('pass')
    with pytest.raises(ValueError): deliver(r,s,'patch',digest([manifest(r),manifest(s),'patch',clean(r)]),j)

def test_delete_blocked(workspace):
    r,s,j=workspace; (s/'app.py').unlink()
    with pytest.raises(ValueError): deliver(r,s,'patch',digest([manifest(r),manifest(s),'patch',clean(r)]),j)

def test_add_rollback(workspace,monkeypatch):
    import app.delivery as d
    r,s,j=workspace; (s/'nested').mkdir(); (s/'nested/new.py').write_text('pass')
    token=digest([manifest(r),manifest(s),'patch',clean(r)])
    def fail(root,*args,**kw):
        if args[0]=='commit': raise RuntimeError('simulated commit failure')
        return git(root,*args,**kw)
    monkeypatch.setattr(d,'git',fail)
    with pytest.raises(RuntimeError): deliver(r,s,'patch',token,j)
    assert not (r/'nested').exists() and (r/'app.py').read_text()=='x=1\n'
    clean(r)

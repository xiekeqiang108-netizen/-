import io
import zipfile
import pytest
from app.udf25.repair_impact import compare
from app.project_inspection import _slot
from test_udf25_r06 import prepare
from test_v20 import client


def pack(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        for p,c in files.items(): z.writestr(p,c)
    return out.getvalue()


def test_transitive_and_test_hints():
    files={'core.py':'x=1','service.py':'import core','tests/test_service.py':'import service','unrelated.py':'pass'}
    old=pack(files); new=pack({**files,'core.py':'x=2'})
    r=compare(old,new)
    assert r['changed']==['core.py'] and r['affected']==['service.py','tests/test_service.py']
    assert r['suggested_tests']==['tests/test_service.py']
    assert r['full_regression_required'] and not r['test_evidence'] and not r['execution_allowed']
    assert r==compare(old,new)


def test_dependency_deltas_and_cycles():
    old=pack({'a.py':'pass','b.py':'import a','c.py':'pass'})
    new=pack({'a.py':'import b\nimport external_unknown','b.py':'import a','c.py':'pass'})
    r=compare(old,new)
    assert ['a.py','b.py'] in r['added_edges'] and r['new_cycle_groups']==[['a.py','b.py']]
    assert r['new_unresolved_imports']==[{'path':'a.py','name':'external_unknown'}]
    assert compare(new,old)['removed_edges']==[['a.py','b.py']]


def test_src_layout_relative_and_ambiguous():
    files={'src/pkg/__init__.py':'','src/pkg/core.py':'x=1','src/pkg/use.py':'from . import core','tests/test_use.py':'import pkg.use'}
    r=compare(pack(files),pack({**files,'src/pkg/core.py':'x=2'}))
    assert 'src/pkg/use.py' in r['affected'] and 'tests/test_use.py' in r['suggested_tests']
    old=pack({'x.py':'pass','src/x.py':'pass','main.py':'pass'})
    new=pack({'x.py':'pass','src/x.py':'pass','main.py':'import x'})
    assert compare(old,new)['new_ambiguous_imports']==[{'path':'main.py','name':'x'}]


def test_parse_failure_and_no_execution(tmp_path):
    target=tmp_path/'must-not-exist'
    old=pack({'bad.py':'def broken(:','main.py':'pass'})
    new=pack({'bad.py':'def broken(:','main.py':f'open({str(target)!r}, "w").write("bad")'})
    r=compare(old,new)
    assert r['parse_errors_before']==r['parse_errors_after']==['bad.py'] and not target.exists()


def test_resource_guard():
    assert _slot.acquire(blocking=False)
    try:
        with pytest.raises(ValueError,match='已有项目检查'): compare(pack({'a.py':'pass'}),pack({'a.py':'x=1'}))
    finally: _slot.release()
    with pytest.raises(ValueError): compare(pack({'../a.py':'pass'}),pack({'a.py':'x=1'}))
    assert compare(pack({'a.py':'pass'}),pack({'a.py':'x=1'}))['changed']==['a.py']


def test_api_approval_binds_impact(tmp_path,monkeypatch):
    from app.udf25 import repair_draft
    _,_,path,route,body=prepare(tmp_path,monkeypatch)
    p=client.post(route+'/preview',json=body); assert p.status_code==200,p.text
    r=p.json(); assert r['impact']['candidate_sha256']==r['revision'] and r['impact']['changed']==['main.py']
    original=repair_draft.compare
    def changed(*args):
        result=original(*args);result['fingerprint']='a'*64;return result
    monkeypatch.setattr(repair_draft,'compare',changed)
    assert client.post(route+'/save',json={**body,'approval':r['approval'],'confirmed':True}).status_code==409
    assert client.get(path+'/workspace').json()['revisions']==[]
    monkeypatch.setattr(repair_draft,'compare',original)
    assert client.post(route+'/save',json={**body,'approval':r['approval'],'confirmed':True}).status_code==200

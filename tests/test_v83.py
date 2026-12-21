from app.impact import analyze
from app import main
from test_v20 import client, project_and_profile


def test_transitive_impact(tmp_path):
    (tmp_path/'pkg').mkdir(); (tmp_path/'tests').mkdir()
    for path, text in {'pkg/__init__.py':'', 'pkg/core.py':'VALUE=1', 'pkg/service.py':'from .core import VALUE', 'tests/test_service.py':'import pkg.service', 'unrelated.py':'import os'}.items():
        (tmp_path/path).write_text(text)
    r=analyze(tmp_path,['pkg/core.py'])
    assert r['affected']==['pkg/service.py','tests/test_service.py']
    assert r['suggested_tests']==['tests/test_service.py']
    assert r['full_regression_required'] and not r['test_evidence']
    (tmp_path/'pkg/core.py').write_text('VALUE=2')
    assert analyze(tmp_path,['pkg/core.py'])['python_snapshot']!=r['python_snapshot']


def test_impact_project_boundary():
    p,_=project_and_profile(); other,_=project_and_profile()
    root=main.ROOT/'projects'/p['slug']
    (root/'core.py').write_text('VALUE=1')
    (root/'service.py').write_text('import core')
    r=client.post(f'/api/projects/{p["id"]}/v2/proposals',json={'title':'Change core','summary':'test','patch_text':'--- a/core.py\n+++ b/core.py\n@@ -1 +1 @@\n-VALUE=1\n+VALUE=2\n'})
    assert r.status_code==200,r.text
    pid=r.json()['id']; url=f'/api/v83/projects/{p["id"]}/proposals/{pid}/impact'
    r=client.get(url); assert r.status_code==200,r.text
    assert r.json()['affected']==['service.py']
    assert client.get(f'/api/v83/projects/{other["id"]}/proposals/{pid}/impact').status_code==404
    assert (root/'core.py').read_text()=='VALUE=1'

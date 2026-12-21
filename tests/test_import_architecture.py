from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.project_import import ImportedBaseline
from test_project_import import upload, archive, client, BASE


def register(files,slug):
    raw=archive(files)
    plan=upload('import-preview',raw,slug).json()
    r=upload('register',raw,slug,plan['approval_fingerprint'])
    assert r.status_code==200,r.text
    return r.json()['project_id']


def test_graph_cycle_relative_and_unresolved(tmp_path):
    flag=tmp_path/'executed'
    pid=register([('src/pkg/a.py','from . import b\nimport requests\n'),('src/pkg/b.py','from .a import f\n'),('src/pkg/entry.py',f'open({str(flag)!r}, "w").write("bad")\n'),('src/pkg/broken.py','def broken(')],'architecture-cycle')
    url=BASE+f'projects/{pid}/architecture'
    r=client.get(url);assert r.status_code==200,r.text
    x=r.json()
    assert x['cycle_groups']==[['src/pkg/a.py','src/pkg/b.py']]
    assert x['parse_errors']==['src/pkg/broken.py']
    assert 'src/pkg/entry.py' in x['no_static_incoming']
    assert any(i['name']=='requests' for i in x['unresolved_imports'])
    assert not flag.exists() and not x['execution_allowed'] and not x['test_evidence']
    assert client.get(url).json()==x
    assert TestClient(app).get(url).status_code==401


def test_ambiguity_and_baseline_tamper():
    pid=register([('mod.py','x=1'),('src/mod.py','x=2'),('entry.py','import mod')],'architecture-ambiguous')
    url=BASE+f'projects/{pid}/architecture'
    x=client.get(url).json()
    assert x['ambiguous_imports']==[{'path':'entry.py','line':1,'name':'mod'}]
    assert not x['edges']
    with SessionLocal() as db:
        db.get(ImportedBaseline,pid).snapshot=b'broken';db.commit()
    assert client.get(url).status_code==409
    assert client.get(BASE+'projects/999999/architecture').status_code==404


def test_import_limit_and_source_integrity(monkeypatch):
    import pytest
    from app import import_architecture as architecture
    from app.project_import import digest
    source=b'import a, b, c\n'
    raw=archive([('main.py',source)])
    monkeypatch.setattr(architecture,'MAX_IMPORTS',2)
    with pytest.raises(ValueError,match='Import reference limit'):
        architecture.analyze(raw,{'main.py':digest(source)})
    with pytest.raises(ValueError,match='Source integrity'):
        architecture.analyze(raw,{'main.py':'0'*64})

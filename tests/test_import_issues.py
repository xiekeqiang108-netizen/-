from uuid import uuid4
from test_project_import import upload, archive, BASE
from test_v20 import client
from app.db import SessionLocal
from app.models import Project
from app.import_issues import ImportIssueLedger


def imported():
    slug='issues-'+uuid4().hex[:10]
    raw=archive([('main.py','def todo():\n    pass\n# TODO: fix\n')])
    pre=upload('import-preview',raw,slug).json()
    return upload('register',raw,slug,pre['approval_fingerprint']).json()['project_id']


def test_ledger_approval_and_binding():
    pid=imported(); path=BASE+f'projects/{pid}/issues'
    assert client.get(path).status_code==404
    p=client.get(path+'-preview').json()
    assert p['plan']['issues'] and all(i['status']=='needs_review' and not i['execution_allowed'] for i in p['plan']['issues'])
    assert any(i['source_sha256'] for i in p['plan']['issues'])
    assert client.post(path,json={'fingerprint':'0'*64}).status_code==409
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    assert client.get(path).json()==p
    assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==409
    with SessionLocal() as db:
        db.get(ImportIssueLedger,pid).issues_json='{}';db.commit()
    assert client.get(path).status_code==409


def test_legacy_entry_points_blocked_even_after_status_change():
    pid=imported()
    for status in ('import_review','active'):
        with SessionLocal() as db:
            db.get(Project,pid).status=status;db.commit()
        assert client.post(f'/api/projects/{pid}/clone-template').status_code==409
        assert client.post(f'/api/projects/{pid}/v2/workflows',json={'title':'test','input_text':'test input text'}).status_code==409
        assert client.post(f'/api/projects/{pid}/v2/proposals',json={'title':'test','summary':'test','patch_text':'test patch'}).status_code==409


def test_gateway_denies_before_network_or_budget():
    import asyncio
    import pytest
    from app.model_gateway import complete
    pid=imported()
    with pytest.raises(ValueError,match='inspection-only'):
        asyncio.run(complete(None, [], project_id=pid))

import json
import sqlite3
from contextlib import closing
import pytest
from app import recovery_switch as sw, upgrade_recovery as recovery
from test_close35_d02 import prepared, run, OLD

@pytest.fixture
def workspace(prepared,tmp_path):
    old,db,upgrade,restored=prepared
    token=recovery.fingerprint(recovery.plan(upgrade,restored))
    recovery.prepare(upgrade,restored,token)
    root=tmp_path/'switch'
    args=(upgrade,restored,root,token)
    approval=sw.fingerprint(sw.plan(*args))
    return old,db,args,approval


def ready(workspace):
    old,db,args,approval=workspace
    sw.prepare(*args,approval)
    return old,db,args[2],approval


def select(root,approval,target):
    return sw.switch(root,approval,target,sw.preview(root,approval,target)['approval'])


def test_round_trip_real_trusted_code_and_database(workspace):
    old,db,root,approval=ready(workspace); before=db.read_bytes()
    s=sw.status(root,approval)
    from pathlib import Path
    assert run(Path(s['code'])/'app.py',s['database'])==b'old 42'
    s=select(root,approval,'new')
    assert run(Path(s['code'])/'app.py',s['database'])==b'new 42'
    s=select(root,approval,'old')
    assert run(Path(s['code'])/'app.py',s['database'])==b'old 42'
    assert s['revision']==2 and not s['production_modified'] and not s['compatibility_verified']
    assert db.read_bytes()==before and (old/'app.py').read_text()==OLD


def test_wrong_preparation_approval(workspace):
    _,_,args,_=workspace
    with pytest.raises(ValueError,match='approval mismatch'): sw.prepare(*args,'wrong')
    assert not args[2].exists()


def test_wrong_and_stale_switch_approval(workspace):
    _,_,root,approval=ready(workspace)
    token=sw.preview(root,approval,'new')['approval']
    with pytest.raises(ValueError,match='approval mismatch'): sw.switch(root,approval,'new','wrong')
    select(root,approval,'new'); select(root,approval,'old')
    with pytest.raises(ValueError,match='approval mismatch'): sw.switch(root,approval,'new',token)
    assert sw.status(root,approval)['revision']==2


def test_corrupt_backup_denied(workspace):
    _,_,args,approval=workspace
    (args[1]/'database.db').write_bytes(b'not sqlite')
    with pytest.raises((ValueError,sqlite3.DatabaseError)): sw.prepare(*args,approval)
    assert not args[2].exists()


def test_schema_change_denied(workspace):
    _,_,root,approval=ready(workspace)
    with closing(sqlite3.connect(root/'new/database.db')) as c:
        c.execute('PRAGMA user_version=99'); c.commit()
    with pytest.raises(ValueError,match='pair changed'): sw.preview(root,approval,'new')
    assert json.loads((root/'pointer.json').read_text())['selected']=='old'


def test_interruption_before_replace(workspace,monkeypatch):
    _,db,root,approval=ready(workspace); before=db.read_bytes()
    def fail(*a): raise OSError('injected replacement failure')
    monkeypatch.setattr(sw.os,'replace',fail)
    with pytest.raises(OSError,match='injected'): select(root,approval,'new')
    s=sw.status(root,approval)
    assert s['selected']=='old' and s['pending_intent'] and db.read_bytes()==before
    with pytest.raises(ValueError,match='Interrupted switch'): sw.preview(root,approval,'new')


def test_interruption_after_replace(workspace,monkeypatch):
    _,db,root,approval=ready(workspace); before=db.read_bytes()
    original=sw.sync_dir; calls=0
    def fail(path):
        nonlocal calls
        calls+=1
        if calls==2: raise OSError('injected after replacement')
        original(path)
    monkeypatch.setattr(sw,'sync_dir',fail)
    with pytest.raises(OSError,match='after replacement'): select(root,approval,'new')
    s=sw.status(root,approval)
    assert s['selected']=='new' and s['revision']==1 and not s['pending_intent'] and db.read_bytes()==before


def test_partial_prepare_not_ready(workspace,monkeypatch):
    _,db,args,approval=workspace; before=db.read_bytes()
    def fail(*a,**kw): raise OSError('injected copy failure')
    monkeypatch.setattr(sw.shutil,'copyfile',fail)
    with pytest.raises(OSError,match='injected'): sw.prepare(*args,approval)
    with pytest.raises(ValueError,match='Missing'): sw.status(args[2],approval)
    assert db.read_bytes()==before


def test_missing_history_denied(workspace):
    _,_,root,approval=ready(workspace)
    select(root,approval,'new'); (root/'intent-1.json').unlink()
    with pytest.raises(ValueError,match='Missing'): sw.status(root,approval)


def test_active_sidecar_denied(workspace):
    _,_,root,approval=ready(workspace)
    (root/'new/database.db-wal').write_bytes(b'')
    with pytest.raises(ValueError,match='sidecars'): sw.preview(root,approval,'new')


def test_hardlinked_database_denied(workspace):
    import os
    _,_,root,approval=ready(workspace)
    os.link(root/'new/database.db',root/'extra.db')
    with pytest.raises(ValueError,match='Hardlinked'): sw.preview(root,approval,'new')


def test_candidate_code_modified_denied(workspace):
    _,_,args,approval=workspace
    (args[0]/'candidate/app.py').write_text('modified')
    with pytest.raises(ValueError,match='Paired artifacts mismatch'): sw.prepare(*args,approval)
    assert not args[2].exists()

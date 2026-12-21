"""D02: trusted synthetic business fixture, no arbitrary candidate executed."""
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
import pytest
from app.bootstrap import initialize
from app.delivery import git
from app.release import export
from app import upgrade, upgrade_recovery as recovery
from app.runtime_lock import exclusive, RuntimeBusy

OLD = 'import sqlite3,sys\nwith sqlite3.connect(sys.argv[1]) as db:\n print("old", db.execute("SELECT SUM(amount) FROM orders").fetchone()[0])\n'
NEW = OLD.replace('"old"','"new"')

@pytest.fixture
def prepared(tmp_path):
    old=tmp_path/'old'; old.mkdir(); (old/'app.py').write_text(OLD)
    src=tmp_path/'src'; src.mkdir(); initialize(src)
    (src/'app.py').write_text(NEW); git(src,'add','app.py'); git(src,'commit','-m','trusted new fixture')
    package=tmp_path/'release.zip'; export(src,package,['app.py'])
    db=tmp_path/'orders.db'
    with closing(sqlite3.connect(db)) as c:
        c.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL)')
        c.executemany('INSERT INTO orders VALUES (?,?)',[(1,12),(2,30)]); c.commit()
    dest=tmp_path/'upgrade'; args=(old,db,package,dest,'app.py')
    with exclusive(tmp_path):
        upgrade.prepare(*args,upgrade.fingerprint(upgrade.plan(*args)))
    return old,db,dest,tmp_path/'restored'


def run(script, db):
    return subprocess.check_output([sys.executable,'-I','-S',str(script),str(db)],timeout=10).strip()


def test_real_joint_recovery_and_original_preserved(prepared,tmp_path):
    old,db,dest,restored=prepared
    before=db.read_bytes()
    assert run(old/'app.py',db)==b'old 42'
    assert run(dest/'candidate/app.py',dest/'database.db')==b'new 42'
    with exclusive(tmp_path):
        with pytest.raises(RuntimeBusy):
            with exclusive(tmp_path): pass
        token=recovery.fingerprint(recovery.plan(dest,restored))
        with pytest.raises(ValueError,match='Approval mismatch'):
            recovery.prepare(dest,restored,'wrong')
        assert not restored.exists()
        recovery.prepare(dest,restored,token)
        assert recovery.verify(restored,token)['verified']
    assert run(restored/'code/app.py',restored/'database.db')==b'old 42'
    assert db.read_bytes()==before and (old/'app.py').read_text()==OLD
    with closing(sqlite3.connect(restored/'database.db')) as c:
        c.execute('INSERT INTO orders VALUES (3,8)'); c.commit()
    assert run(restored/'code/app.py',restored/'database.db')==b'old 50'
    assert run(old/'app.py',db)==b'old 42'
    with pytest.raises(ValueError,match='Recovery copy mismatch'): recovery.verify(restored,token)


def test_snapshot_modified_before_first_preview(prepared):
    old,db,dest,restored=prepared
    with closing(sqlite3.connect(dest/'database.db')) as c:
        c.execute('UPDATE orders SET amount=999'); c.commit()
    with pytest.raises(ValueError,match='Prepared artifacts mismatch'): recovery.plan(dest,restored)
    assert not restored.exists() and run(old/'app.py',db)==b'old 42'


def test_legacy_unsealed_record_denied(prepared):
    _,_,dest,restored=prepared
    path=dest/'record.json'; r=json.loads(path.read_text())
    del r['prepared_artifacts']; del r['prepared_fingerprint']; path.write_text(json.dumps(r))
    with pytest.raises(ValueError,match='legacy unsealed'): recovery.plan(dest,restored)
    assert not restored.exists()


def test_recovery_copy_bound_to_approved_destination(prepared,tmp_path):
    _,_,dest,restored=prepared
    token=recovery.fingerprint(recovery.plan(dest,restored))
    recovery.prepare(dest,restored,token)
    moved=tmp_path/'moved'; shutil.copytree(restored,moved)
    with pytest.raises(ValueError,match='Recovery record mismatch'): recovery.verify(moved,token)


def test_copy_failure_preserves_sources_and_failed_record(prepared,monkeypatch):
    old,db,dest,restored=prepared
    token=recovery.fingerprint(recovery.plan(dest,restored)); before=db.read_bytes()
    def fail(*args,**kwargs): raise OSError('injected copy failure')
    monkeypatch.setattr(recovery.shutil,'copyfile',fail)
    with pytest.raises(OSError,match='injected copy failure'): recovery.prepare(dest,restored,token)
    assert json.loads((restored/'recovery.json').read_text())['state']=='failed'
    assert db.read_bytes()==before and (old/'app.py').read_text()==OLD
    with pytest.raises(ValueError,match='Recovery record mismatch'): recovery.verify(restored,token)

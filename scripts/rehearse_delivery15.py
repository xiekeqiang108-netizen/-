"""Offline CLI demonstration. Uses only the fixed trusted listing test in this package."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run():
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    source = Path(__file__).resolve().parents[1]
    os.chdir(source)
    with tempfile.TemporaryDirectory(prefix="udf-15-demo-") as scratch:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("UDF_", "GIT_"))
        }
        env.update(
            UDF_RUNTIME_ROOT=scratch,
            UDF_ENABLE_SCHEDULER="0",
            UDF_ALLOW_CLOUD="0",
            UDF_OWNER_TOKEN="test-only-token-012345678901234567890",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        )
        subprocess.run(
            [sys.executable, "-B", "-c", DEMO], env=env, check=True, timeout=150
        )


DEMO = r"""
import sys,os,json,subprocess,sqlite3
from pathlib import Path
import pytest
sys.path.insert(0,str(Path.cwd()/'tests'))
from test_v61 import test_listing_release_chain
from test_v20 import project_and_profile
from app.db import ROOT, DB_PATH, engine
assert ROOT == Path(os.environ['UDF_RUNTIME_ROOT']).resolve()
out=ROOT/'trial'
out.mkdir()
with pytest.MonkeyPatch.context() as mp:
    test_listing_release_chain(mp,out)
other,_=project_and_profile()
engine.dispose()
def command(*args):
    return json.loads(subprocess.check_output([sys.executable,'-B','-m','app.delivery_recovery',*map(str,args)],text=True,timeout=30))
db=sqlite3.connect(DB_PATH)
proposal,pid,slug=db.execute("SELECT e.id,e.project_id,p.slug FROM execution_proposals e JOIN projects p ON p.id=e.project_id WHERE e.status='delivered'").fetchone()
assert pid!=other['id']
assert len(command('--history',pid))==1
workspace=ROOT/'projects'/slug
def tests():
    return subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider'],cwd=workspace,capture_output=True,text=True,timeout=30)
assert tests().returncode==0
plan=command('--rollback',pid,proposal)
assert plan['restore']==['listing.py']
print('Preview matched one changed file',flush=True)
def assistant(*values):
    return subprocess.check_output([sys.executable,'-X','utf8','scripts/delivery_assistant15.py'],
        input='\n'.join(map(str,values))+'\n',encoding='utf-8',timeout=45)
assert plan['point'] in assistant(1,pid)
assert plan['approval'] in assistant(2,pid,proposal,'')
assert plan['approval'] in assistant(2,pid,proposal,'incorrect')
assert tests().returncode==0
assert 'verified' in assistant(2,pid,proposal,plan['approval'])
assert db.execute('SELECT status FROM execution_proposals WHERE id=?',(proposal,)).fetchone()==('rolled_back',)
assert db.execute('SELECT slug FROM projects WHERE id=?',(other['id'],)).fetchone()==(other['slug'],)
assert len(command('--history',pid))==2 and not command('--history',other['id'])
assert db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
assert not db.execute('PRAGMA foreign_key_check').fetchall()
db.close()
assert 'len(title)' not in (workspace/'listing.py').read_text()
again=tests()
assert again.returncode==1 and 'test_title' in again.stdout and '1 failed' in again.stdout
print('PASS: original bug reproduced as expected. Code and metadata restored. Later project preserved.')
"""


if __name__ == "__main__":
    run()

import subprocess, sys, zipfile
import pytest
from app.bootstrap import initialize
from app.delivery import git
from app.release import export,verify

def test_independent_release(tmp_path):
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    (root/'project_config.json').write_text('{"internal":true}')
    git(root,'add','.'); git(root,'commit','-m','config')
    out=tmp_path/'release.zip'
    export(root,out,['app.py','tests/test_smoke.py','pytest.ini'])
    assert set(verify(out)['files'])=={'app.py','tests/test_smoke.py','pytest.ini'}
    dest=tmp_path/'standalone'
    with zipfile.ZipFile(out) as z: z.extractall(dest)
    assert subprocess.check_output([sys.executable,'-I','app.py'],cwd=dest).strip()==b'ready'
    with pytest.raises(FileExistsError): export(root,out,['app.py'])
    for name in ['project_config.json','../app.py','.git/config','missing.py']:
        with pytest.raises((ValueError,subprocess.CalledProcessError)): export(root,tmp_path/'bad.zip',[name])
    with zipfile.ZipFile(out,'a') as z: z.writestr('unexpected.txt','x')
    with pytest.raises(ValueError): verify(out)

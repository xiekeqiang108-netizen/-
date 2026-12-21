import hashlib, json, subprocess, sys, zipfile, venv
import pytest
from app.bootstrap import initialize
from app.release import export
from app.deploy import prepare


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def test_deploy_independent(tmp_path):
    root=tmp_path/'project'; root.mkdir(); initialize(root)
    package=tmp_path/'release.zip'; export(root,package,['app.py'])
    dest=tmp_path/'installed'
    with pytest.raises(ValueError): prepare(package,dest,'app.py','wrong')
    assert not dest.exists()
    assert prepare(package,dest,'app.py',sha(package))['status']=='prepared'
    assert ' --without-pip ' in (dest/'install.bat').read_text()
    venv.EnvBuilder(with_pip=False).create(dest/'.venv')
    exe=dest/'.venv'/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
    assert subprocess.check_output([str(exe),'-E','-s','app.py'],cwd=dest).strip()==b'ready'
    with pytest.raises(FileExistsError): prepare(package,dest,'app.py',sha(package))


@pytest.mark.parametrize('name',['../escape.py','CON.py','app.PY','start.bat','app.py/child.py'])
def test_reject_unsafe_package(tmp_path,name):
    package=tmp_path/'bad.zip'; payload={'app.py':b'print(1)',name:b'x'}
    with zipfile.ZipFile(package,'w') as z:
        for n,b in payload.items(): z.writestr(n,b)
        z.writestr('release_manifest.json',json.dumps({'files':{n:hashlib.sha256(b).hexdigest() for n,b in payload.items()}}))
    dest=tmp_path/'installed'
    with pytest.raises(ValueError): prepare(package,dest,'app.py',sha(package))
    assert not dest.exists()

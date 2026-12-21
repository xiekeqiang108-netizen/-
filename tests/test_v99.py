import hashlib, json, zipfile, stat
import pytest
from app.release import verify
from app.deploy import prepare

@pytest.mark.parametrize('kind',['traversal','directory_case','oversized','symlink','reserved'])
def test_release_and_deploy_reject_same_invalid_package(tmp_path,kind):
    payload={'app.py':b'print(1)'}
    name,body={'traversal':('../escape.py',b'x'), 'directory_case':('LIB/b.py',b'x'),
               'oversized':('huge.txt',b'x'*2_000_001),'symlink':('link.py',b'app.py'),
               'reserved':('start.bat',b'echo x')}[kind]
    payload[name]=body
    if kind=='directory_case': payload['lib/a.py']=b'x'
    package=tmp_path/'bad.zip'
    with zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as z:
        for n,data in payload.items():
            if kind=='symlink' and n==name:
                info=zipfile.ZipInfo(n); info.create_system=3; info.external_attr=(stat.S_IFLNK|0o777)<<16
                z.writestr(info,data)
            else: z.writestr(n,data)
        z.writestr('release_manifest.json',json.dumps({'files':{n:hashlib.sha256(b).hexdigest() for n,b in payload.items()}}))
    with pytest.raises(ValueError): verify(package)
    dest=tmp_path/'installed'
    with pytest.raises(ValueError): prepare(package,dest,'app.py',hashlib.sha256(package.read_bytes()).hexdigest())
    assert not dest.exists()

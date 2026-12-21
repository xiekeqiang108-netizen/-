from uuid import uuid4
import pytest
from app import main, services
from test_v20 import client, project_and_profile
from test_v50 import link


def test_create_existing_workspace():
    slug='existing-'+uuid4().hex
    path=main.ROOT/'projects'/slug
    path.mkdir(parents=True); (path/'README.md').write_text('untouched')
    r=client.post('/api/projects',json={'name':slug,'slug':slug})
    assert r.status_code==409
    assert (path/'README.md').read_text()=='untouched'
    assert not any(p['slug']==slug for p in client.get('/api/projects').json())


def test_linked_checkpoint(tmp_path):
    p,_=project_and_profile()
    path=main.ROOT/'projects'/p['slug']
    import shutil
    shutil.rmtree(path)
    link(path,tmp_path)
    assert client.post(f"/api/projects/{p['id']}/checkpoint").status_code==409
    assert not (tmp_path/'.git').exists()
    path.unlink()


def test_linked_backup(tmp_path,monkeypatch):
    monkeypatch.setattr(services,'BACKUP_DIR',tmp_path)
    target=tmp_path/'target.db'; target.write_bytes(b'untouched')
    alias=tmp_path/'udf_20260101_000000.db'
    try: alias.symlink_to(target)
    except OSError: pytest.skip('OS does not permit symlinks')
    with pytest.raises(ValueError,match='Linked'): services.restore_backup(alias.name)
    assert target.read_bytes()==b'untouched'

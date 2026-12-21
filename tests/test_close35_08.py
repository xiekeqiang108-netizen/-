import hashlib
import os
import pytest
from app.quality import manifest
from app.code_context import snapshot
from app.path_guard import read_single_file


def test_regular(tmp_path):
    p = tmp_path / 'main.py'
    p.write_bytes(b'x=1')
    assert manifest(tmp_path) == {'main.py': hashlib.sha256(b'x=1').hexdigest()}
    assert read_single_file(p, 2) == b'x='


@pytest.mark.skipif(os.name != 'nt', reason='NTFS lstat/fstat ctime precision differs on Windows')
def test_windows_fresh_file_ctime_precision(tmp_path, monkeypatch):
    p = tmp_path / 'main.py'
    p.write_bytes(b'x=1')
    real = os.stat
    actual = real(p, follow_symlinks=False)

    class Stale:
        st_ctime_ns = actual.st_ctime_ns - 515100

        def __getattr__(self, name):
            return getattr(actual, name)

    def fake(path, *, follow_symlinks=True):
        if str(path) == str(p) and follow_symlinks is False:
            return Stale()
        return real(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, 'stat', fake)
    assert read_single_file(p) == b'x=1'


@pytest.mark.parametrize('reader', [manifest, lambda root: snapshot(root, ['main.py'])])
def test_other_project_hardlink(tmp_path, reader):
    a = tmp_path / 'a'
    a.mkdir()
    b = tmp_path / 'b.py'
    b.write_bytes(b'x=1')
    os.link(b, a / 'main.py')
    with pytest.raises(ValueError):
        reader(a)


def test_swap_before_open(tmp_path, monkeypatch):
    p = tmp_path / 'main.py'
    p.write_bytes(b'x=1')
    other = tmp_path / 'other.py'
    other.write_bytes(b'x=2')
    original = os.open

    def replace(path, flags):
        other.replace(path)
        return original(path, flags)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'open', replace)
        with pytest.raises(ValueError, match='replaced'):
            read_single_file(p)


def test_directory_link(tmp_path):
    a = tmp_path / 'a'
    a.mkdir()
    try:
        (a / 'nested').symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip('Directory links unavailable')
    with pytest.raises(ValueError):
        manifest(a)


def test_directory_swap(tmp_path, monkeypatch):
    from app import quality
    root = tmp_path / 'project'
    root.mkdir()
    (root / 'main.py').write_bytes(b'x=1')

    def swap(path):
        data = read_single_file(path)
        root.rename(tmp_path / 'previous')
        root.mkdir()
        return data

    monkeypatch.setattr(quality, 'read_single_file', swap)
    with pytest.raises(ValueError, match='directory replaced'):
        manifest(root)

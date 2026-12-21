import subprocess
import pytest
from app.parser_gateway import locate_trusted, analyze_archive


def test_denied(tmp_path):
    with pytest.raises(PermissionError):
        locate_trusted(tmp_path, 'a.py', 1, 0)


def test_alias(tmp_path):
    pytest.importorskip('jedi')
    (tmp_path/'helper.py').write_text('def work():\n    pass\n')
    (tmp_path/'main.py').write_text('from helper import work as run\nrun()\n')
    result = locate_trusted(tmp_path, 'main.py', 2, 1, trusted=True)
    assert result['targets'][0]['name'] == 'work'
    assert not result['sandboxed'] and not result['execution_allowed']


def test_timeout(tmp_path, monkeypatch):
    (tmp_path/'a.py').write_text('x=1')
    def fail(*a, **kw):
        raise subprocess.TimeoutExpired('worker', 1)
    monkeypatch.setattr(subprocess, 'run', fail)
    monkeypatch.setattr('scripts.windows_job.run_windows', lambda *a, **kw: ('timeout', None, True, True))
    with pytest.raises(TimeoutError):
        locate_trusted(tmp_path, 'a.py', 1, 0, trusted=True)


def test_invalid_parser():
    with pytest.raises(ValueError):
        analyze_archive(b'', 'unknown')


def test_outside(tmp_path):
    root=tmp_path/'root'; root.mkdir()
    (tmp_path/'a.py').write_text('x=1')
    with pytest.raises(ValueError):
        locate_trusted(root, '../a.py', 1, 0, trusted=True)

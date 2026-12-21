import hashlib
import json

import pytest

from scripts import prepare_release as release


def test_prepare_release_copies_only_runtime_allowlist(tmp_path):
    target = tmp_path / 'release'
    summary = release.build_release(target)
    assert summary['file_count'] > 0 and summary['total_bytes'] > 0
    assert (target / 'app' / 'main.py').is_file()
    assert (target / 'handoff' / 'start21.py').is_file()
    assert (target / 'scripts' / 'windows_job.py').is_file()
    assert (target / 'examples' / 'LineUnique20O.zip').is_file()
    assert (target / 'START_21.bat').is_file()
    assert (target / 'docs' / 'RELEASE_PACKAGING.md').is_file()
    runtime = (release.SOURCE / 'requirements-runtime.txt').read_text(encoding='utf-8')
    assert (target / 'requirements.txt').read_text(encoding='utf-8') == runtime
    assert 'pytest' not in runtime and 'ruff' not in runtime and 'networkx' not in runtime
    assert not (target / '.venv').exists()
    assert not (target / '.udf21').exists()
    assert not (target / 'tests').exists()
    assert not (target / 'docs' / 'evidence21').exists()
    assert not (target / 'docs' / 'evidence_windows_d04_20261221_111638').exists()
    assert not any(p.name == '__pycache__' for p in target.rglob('__pycache__'))
    manifest = json.loads((target / 'RELEASE_MANIFEST.json').read_text(encoding='utf-8'))
    assert manifest['file_count'] == summary['file_count']
    assert manifest['files']['requirements.txt'] == hashlib.sha256(runtime.encode()).hexdigest()
    assert manifest['build']


def test_prepare_release_refuses_nonempty_target_without_touching_files(tmp_path):
    target = tmp_path / 'release'
    target.mkdir()
    keep = target / 'keep.txt'
    keep.write_text('user-data', encoding='utf-8')
    with pytest.raises(FileExistsError):
        release.build_release(target)
    assert keep.read_text(encoding='utf-8') == 'user-data'
    assert sorted(p.name for p in target.iterdir()) == ['keep.txt']


def test_prepare_release_refuses_target_inside_source(tmp_path):
    with pytest.raises(ValueError):
        release.build_release(release.SOURCE / 'release-inside-source')
    assert not (release.SOURCE / 'release-inside-source').exists()

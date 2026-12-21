import sqlite3
import zipfile
import pytest
from fastapi import HTTPException
from app.udf25 import route_guards as guards, router


def test_legacy_guard_keeps_router_override(monkeypatch, tmp_path):
    legacy = tmp_path / 'legacy.db'
    monkeypatch.setattr(router, 'WORKSPACE_DB_PATH', legacy)
    monkeypatch.setattr(guards, 'DATA_DIR', tmp_path)
    guards._legacy_guard()
    legacy.write_bytes(b'original')
    with pytest.raises(HTTPException) as exc:
        guards._legacy_guard()
    assert exc.value.status_code == 409
    assert legacy.read_bytes() == b'original'
    legacy.unlink()
    (tmp_path / 'udf25_workspace.db').touch()
    with pytest.raises(HTTPException):
        guards._legacy_guard()


@pytest.mark.parametrize('error,status', [(PermissionError(),403),(sqlite3.IntegrityError(),409),(FileNotFoundError(),409),(ValueError('bad'),409),(zipfile.BadZipFile('bad'),409)])
def test_shared_error_mapping(error,status):
    with pytest.raises(HTTPException) as exc:
        guards._map_error(error)
    assert exc.value.status_code == status


def test_unknown_error_not_swallowed():
    error = RuntimeError('unexpected')
    with pytest.raises(RuntimeError) as exc:
        guards._map_error(error)
    assert exc.value is error

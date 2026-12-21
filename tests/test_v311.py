from pathlib import Path
import os
from local_http import TestClient
from app.main import app, ROOT, SANDBOX_ROOT
from app.db import DB_PATH
from app.services import BACKUP_DIR

def test_runtime_isolation():
    root = Path(os.environ['UDF_RUNTIME_ROOT']).resolve()
    assert ROOT == root
    assert all(p.is_relative_to(root) for p in (DB_PATH, SANDBOX_ROOT, BACKUP_DIR))
    assert root != Path(__file__).resolve().parents[1]

def test_lifespan_disabled():
    with TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="}) as client:
        assert client.get('/api/health').json()['version'] == Path("VERSION").read_text().strip()

from pathlib import Path
from local_http import TestClient
from app.main import app, RepairRequest
import pytest
from pydantic import ValidationError
client=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="})

def test_repair_requires_approval():
    assert client.post('/api/projects/1/v2/proposals/1/repair',json={'profile_id':1}).status_code == 403

def test_repair_limit():
    with pytest.raises(ValidationError): RepairRequest(profile_id=1,max_attempts=4)

def test_missing_proposal():
    assert client.post('/api/projects/999999/v2/proposals/999999/repair',json={'profile_id':1,'approved':True}).status_code == 404

def test_version():
    assert client.get('/api/health').json()['version']==Path("VERSION").read_text().strip()

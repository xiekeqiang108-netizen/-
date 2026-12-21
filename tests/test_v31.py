from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.scheduler import claim, Schedule
from app.scheduler_recovery import recover
from uuid import uuid4

def test_scheduler():
    c=TestClient(app, headers={"Authorization": "Basic b3duZXI6dGVzdC1vbmx5LXRva2VuLTAxMjM0NTY3ODkwMTIzNDU2Nzg5MA=="}); slug="sched"+uuid4().hex[:10]
    p=c.post("/api/projects",json={"name":slug,"slug":slug}).json()
    w=c.post(f"/api/projects/{p['id']}/v2/workflows",json={"title":"Scheduler","input_text":"Test requirements"}).json()["workflow"]["id"]
    c.post("/api/v30/queue",json={"workflow_id":w,"priority":100})
    from app.models import AIProfile
    with SessionLocal() as db:
        profile=AIProfile(name=slug,provider="ollama",base_url="http://127.0.0.1:11434/v1",model="test",api_key_env="TEST_KEY")
        db.add(profile); db.commit(); pid=profile.id
    assert c.post(f"/api/v31/schedule/{w}",json={"profile_id":pid}).status_code==403
    assert c.post(f"/api/v31/schedule/{w}",json={"profile_id":pid,"approved":True}).status_code==200
    assert c.post(f"/api/v30/advance/{w}",json={"profile_id":pid}).status_code==409
    with SessionLocal() as db:
        assert claim(db)==w
        assert claim(db) is None
        assert recover(db)==1
        assert db.get(Schedule,w).state=="error"
    assert c.post(f"/api/v31/schedule/{w}/retry").status_code==200

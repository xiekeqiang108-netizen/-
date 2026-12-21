from test_v20 import client, project_and_profile
from app import strategy_insights as insights
from app.db import SessionLocal
from app.feedback import Feedback
from app.learning import Lesson
from app.knowledge import Knowledge


def test_evidence_bound_strategy_draft(monkeypatch):
    p,_=project_and_profile(); other,_=project_and_profile(); pid=p['id']
    # Synthetic evidence fixture; no real runner or causal inference.
    monkeypatch.setattr(insights,'evidence',lambda db,pid,tid: (f'hash{tid}','runner_pass'))
    with SessionLocal() as db:
        from app.v20_models import TestRun
        runs = [TestRun(project_id=pid,test_name=f'synthetic-{i}',status='passed') for i in range(3)]
        db.add_all(runs)
        db.flush()
        source, first, second = [r.id for r in runs]
        k=Knowledge(project_id=pid,kind='practice',title='fixture',body='UNTRUSTED RAW TEXT',source='fixture',status='approved')
        db.add(k); db.flush()
        lesson=Lesson(project_id=pid,test_id=source,fingerprint='fixture',evidence_hash=f'hash{source}',evidence_level='runner_pass',title='fixture',body='raw',status='approved',knowledge_id=k.id)
        db.add(lesson); db.flush(); lid=lesson.id
        for tid in (first,second):
            db.add(Feedback(project_id=pid,lesson_id=lid,test_id=tid,outcome='unhelpful',evidence_hash=f'hash{tid}',evidence_level='runner_pass'))
        db.commit()
    url=f'/api/v74/projects/{pid}/strategy-insights/developer'
    p=client.get(url).json(); assert p['eligible'] and not p['causality_proven'] and 'UNTRUSTED' not in p['candidate']
    assert not client.get(url.replace(f'/projects/{pid}/',f'/projects/{other["id"]}/')).json()['eligible']
    assert client.post(url+'/draft',json={'fingerprint':'wrong'}).status_code==409
    r=client.post(url+'/draft',json={'fingerprint':p['fingerprint']}); assert r.status_code==200,r.text
    assert not r.json()['approved']
    assert client.post(url+'/draft',json={'fingerprint':p['fingerprint']}).status_code==409
    assert client.get(f'/api/v64/projects/{pid}/strategies').json()['active']=={}
    with SessionLocal() as db:
        db.get(Lesson,lid).status='withdrawn'; db.commit()
    assert not client.get(url).json()['eligible']
    assert client.post(url+'/draft',json={'fingerprint':p['fingerprint']}).status_code==409

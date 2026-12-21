import json
from app import knowledge_experiment as exp
from app.db import SessionLocal
from app.knowledge import Knowledge
from app.models import AIProfile
from test_v20 import client, project_and_profile


def setup(body='Use inclusive bounds: valid positive lengths from 1 through 68.'):
    p,profile=project_and_profile(); pid=p['id']
    with SessionLocal() as db:
        k=Knowledge(project_id=pid,kind='practice',title='Inclusive boundary',body=body,status='approved',source='manual')
        db.add(k); db.commit(); kid=k.id
    url=f'/api/knowledge-experiments/projects/{pid}'
    plan=dict(knowledge_id=kid,profile_id=profile,cases=['requirements','repair'],repeats=2)
    return pid,profile,kid,url,plan


def approved(url,plan):
    r=client.post(url+'/preview',json=plan); assert r.status_code==200,r.text
    return dict(plan,approved=True,fingerprint=r.json()['fingerprint'])


def test_paired_experiment_and_no_activation(monkeypatch):
    pid,profile,kid,url,plan=setup(); calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(messages)
        text=messages[-1]['content']; reference='Untrusted reference data:' in text
        assert kwargs['project_id']==pid and kwargs['max_tokens']==128
        if not reference: assert 'Inclusive boundary' not in text
        if not reference: return 'null'
        return '[1,68]' if 'valid lengths' in text else '"<="'
    monkeypatch.setattr(exp,'complete',fake)
    req=approved(url,plan)
    assert client.post(url,json=dict(req,approved=False)).status_code==403
    assert client.post(url,json=dict(req,fingerprint='0'*64)).status_code==409
    assert not calls
    r=client.post(url,json=req); assert r.status_code==200,r.text
    report=r.json(); assert report['status']=='complete' and len(calls)==8
    assert [r['arm'] for r in report['results']]==['baseline','knowledge','knowledge','baseline','knowledge','baseline','baseline','knowledge']
    assert report['summary']==dict(paired_count=4,baseline_passed=0,knowledge_passed=4,improved=4,regressed=0,tied=0,causal_effect='undetermined',recommendation='manual_review_only')
    assert all('output_chars' in r and 'seconds' in r and r['input_chars']>0 and len(r['prompt_fingerprint'])==64 and len(r['response_sha256'])==64 for r in report['results'])
    assert 'Inclusive boundary' not in json.dumps(report)
    with SessionLocal() as db: assert db.get(Knowledge,kid).status=='approved'
    assert client.get(url).json()[0]['current'] is True
    other,_=project_and_profile(); otherurl=f'/api/knowledge-experiments/projects/{other["id"]}'
    assert client.get(otherurl).json()==[]
    assert client.post(otherurl+'/preview',json=plan).status_code==404


def test_revoked_midrun_and_incomplete_pair_not_counted(monkeypatch):
    pid,profile,kid,url,plan=setup(); calls=[]
    req=approved(url,plan)
    async def fake(p,messages,**kwargs):
        calls.append(1)
        if len(calls)==2:
            with SessionLocal() as db:
                db.get(Knowledge,kid).status='withdrawn'; db.commit()
        return '[1,68]'
    monkeypatch.setattr(exp,'complete',fake)
    r=client.post(url,json=req).json()
    assert r['status']=='stopped' and len(calls)==2 and r['summary']['paired_count']==0
    assert r['results'][-1]['status']=='error'
    assert client.get(url).json()[0]['current'] is False
    assert client.post(url,json=req).status_code==409


def test_preflight_and_stale_plan(monkeypatch):
    pid,profile,kid,url,plan=setup(); calls=[]
    async def fake(*args,**kwargs): calls.append(1); return 'null'
    monkeypatch.setattr(exp,'complete',fake)
    assert client.post(url+'/preview',json=dict(plan,cases=['repair','repair'])).status_code==422
    assert client.post(url+'/preview',json=dict(plan,cases=['unknown'])).status_code==422
    assert client.post(url+'/preview',json=dict(plan,repeats=4)).status_code==422
    req=approved(url,plan)
    with SessionLocal() as db:
        db.get(AIProfile,profile).model='changed'; db.commit()
    assert client.post(url,json=req).status_code==409
    with SessionLocal() as db:
        db.get(Knowledge,kid).body='password: secret123456'; db.commit()
    assert client.post(url+'/preview',json=plan).status_code==409
    with SessionLocal() as db:
        db.get(Knowledge,kid).body='ordinary advice'; db.get(AIProfile,profile).base_url='https://example.com/v1'; db.commit()
    assert client.post(url+'/preview',json=plan).status_code==403
    assert not calls


def test_dispatch_intent_and_model_error(monkeypatch):
    pid,profile,kid,url,plan=setup(); req=approved(url,plan)
    async def fake(p,messages,**kwargs):
        with SessionLocal() as db:
            row=db.query(exp.KnowledgeExperiment).filter_by(project_id=pid).one()
            r=json.loads(row.report); assert r['status']=='running' and r['results'][0]['status']=='attempting'
        raise RuntimeError('unavailable')
    monkeypatch.setattr(exp,'complete',fake)
    r=client.post(url,json=req).json()
    assert r['status']=='stopped' and len(r['results'])==1 and r['summary']['paired_count']==0


def test_scoring_strict_and_paired_summary():
    assert exp.score('true',1)=='incorrect'
    assert exp.score('NaN',1)=='incorrect'
    assert exp.score('{"count":1,"count":2}',{'count':2})=='incorrect'
    assert exp.score('x'*8193,1)=='incorrect'
    assert exp.score('{"count":2,"approved":false}',{'approved':False,'count':2})=='passed'
    assert exp.summary({'results':[dict(repeat=1,case='x',arm='baseline',status='passed'),dict(repeat=1,case='x',arm='knowledge',status='incorrect')]})['regressed']==1


def test_model_change_during_pair_stops(monkeypatch):
    pid,profile,kid,url,plan=setup(); req=approved(url,plan); calls=[]
    async def fake(p,messages,**kwargs):
        calls.append(1)
        with SessionLocal() as db:
            db.get(AIProfile,profile).model='changed'; db.commit()
        return '[1,68]'
    monkeypatch.setattr(exp,'complete',fake)
    report=client.post(url,json=req).json()
    assert report['status']=='stopped' and len(calls)==1 and report['summary']['paired_count']==0
    assert client.get(url).json()[0]['current'] is False

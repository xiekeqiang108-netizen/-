import json
from app import code_experiment as code, knowledge_experiment as exp, main
from test_knowledge_experiment import setup, approved, client
from app.db import SessionLocal
from app.knowledge import Knowledge


def test_runner_overrides_image_default_entrypoint(tmp_path):
    command=main._docker_test_command(tmp_path)
    assert '--entrypoint' in command
    assert command[command.index('--entrypoint')+1]=='python'
    assert command[command.index('--entrypoint')+2]==main.DOCKER_TEST_IMAGE
    assert command[-5:]==['-m','pytest','-q','-p','no:cacheprovider']


def test_candidate_rules_real_execution():
    title=code.CASES[0][2]; net=code.CASES[1][2]
    assert code.assess(json.dumps(title['baseline']),title)['test_passed']==19
    assert code.assess('"nonblank and 1 <= length <= 68"',title)['test_passed']==20
    assert code.assess(json.dumps(net['baseline']),net)['test_passed']<10
    good=code.assess('"gross - fee - refund"',net)
    assert good['test_passed']==10 and all(good['case_checks'])
    assert good['candidate']=='gross - fee - refund'
    assert code.assess('"1"',title)['test_passed']==0 # exact bool, not integer


def test_candidate_forbidden_syntax():
    fixture=code.CASES[0][2]
    for value in ['__import__("os").system("id")','length.__class__','[x for x in []]','2**10000','length * length','secret','lambda: 1','(length := 1)','"text"','True\nFalse','1'+' + 1'*70,'0x123456789']:
        r=code.assess(json.dumps(value),fixture)
        assert r['candidate_status']=='rejected' and 'candidate' not in r, value
    assert code.assess('not JSON',fixture)['candidate_status']=='rejected'


def test_code_pair_real_scoring_with_mock_model(monkeypatch):
    pid,profile,kid,url,plan=setup(); plan.update(cases=['code_title_rule','code_order_net'],repeats=1)
    req=approved(url,plan); calls=[]
    async def fake(p,messages,**kwargs):
        text=messages[-1]['content']; calls.append(text)
        assert 'test_passed' not in text and 'case_checks' not in text
        knowledge='Untrusted reference data:' in text
        if 'nonblank' in text: return json.dumps('nonblank and 1 <= length <= 68' if knowledge else 'nonblank and 0 < length < 68')
        return json.dumps('gross - fee - refund' if knowledge else 'gross - fee + refund')
    monkeypatch.setattr(exp,'complete',fake)
    result=client.post(url,json=req); assert result.status_code==200,result.text
    report=result.json(); assert report['status']=='complete' and report['summary']['improved']==2
    assert len(calls)==4 and report['plan']['code_suite']==code.SUITE
    assert all('code_evidence' in row for row in report['results'])
    assert client.get(url).json()[0]['current'] is True
    with SessionLocal() as db: assert db.get(Knowledge,kid).status=='approved'


def test_code_pair_revocation_does_not_score_stale_candidate(monkeypatch):
    pid,profile,kid,url,plan=setup(); plan.update(cases=['code_title_rule'],repeats=1)
    req=approved(url,plan); calls=[]
    async def fake(*args,**kwargs):
        calls.append(1)
        if len(calls)==2:
            with SessionLocal() as db:
                db.get(Knowledge,kid).status='withdrawn'; db.commit()
        return '"nonblank and 1 <= length <= 68"'
    monkeypatch.setattr(exp,'complete',fake)
    report=client.post(url,json=req).json()
    assert report['status']=='stopped' and report['summary']['paired_count']==0
    assert 'code_evidence' not in report['results'][-1]

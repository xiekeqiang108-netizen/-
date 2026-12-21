import asyncio
import hashlib
import json
import subprocess
import pytest
from app import paired_repair as repair, paired_execution as execution, paired_workspace as pair, paired_scoring
from app.db import SessionLocal
from app.models import AIProfile
from test_paired_execution import setup as setup_pair
from test_knowledge_experiment import setup as setup_knowledge


def inputs(tmp, monkeypatch):
    args, token, out = setup_pair(tmp)
    calls = []
    def fake(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if len(calls)==1 else 0, 'AssertionError: private-log-marker', '')
    monkeypatch.setattr(execution, 'run_bounded', fake)
    execution.execute(*args, token, out)
    pid, profile, kid, _, _ = setup_knowledge('Subtract refunds.')
    report = out/'report.json'
    return (*args, report, hashlib.sha256(report.read_bytes()).hexdigest(), 'A', pid, profile, None, 'Fix net calculation'), kid


def test_repair_to_fresh_workspace_and_score(tmp_path, monkeypatch):
    args, _ = inputs(tmp_path, monkeypatch); calls=[]
    async def fake(p, messages, **kwargs):
        calls.append(messages)
        body=json.loads(messages[-1]['content'])
        assert body['reported_failure']['signals']==['assertion']
        assert 'private-log-marker' not in messages[-1]['content']
        assert 'reference_knowledge' not in body
        return json.dumps({'calc.py':'def net(x,y): return x-y\n','helper.py':'x=3\n'})
    monkeypatch.setattr(repair,'complete',fake)
    with SessionLocal() as db:
        token=repair.preview(db,*args)['fingerprint']
        with pytest.raises(ValueError): asyncio.run(repair.repair(db,*args,approval='0'*64,output=tmp_path/'bad'))
        result=asyncio.run(repair.repair(db,*args,approval=token,output=tmp_path/'repair'))
    assert result['status']=='repair_draft_not_tested' and len(calls)==1
    new=json.loads((tmp_path/'repair/specification.json').read_text())
    assert new['B']==args[2]['B'] and new['A']['helper.py']=='x=3\n'
    assert (args[3]/'A/calc.py').read_text()=='def net(x,y): return x+y\n'
    dest=tmp_path/'newpair'; approval=result['workspace_preview']['fingerprint']
    pair.prepare(args[0],args[1],new,dest,approval)
    scored=paired_scoring.score_pair(args[0],args[1],new,dest,approval)
    assert scored['arms']['A']['test_passed']==7 and not scored['whole_program_verified']


def test_passing_arm_and_stale_report_blocked(tmp_path, monkeypatch):
    args,_=inputs(tmp_path,monkeypatch)
    with SessionLocal() as db:
        passing=(*args[:8],'B',*args[9:])
        with pytest.raises(ValueError,match='failed arm'): repair.preview(db,*passing)
        args[6].write_text(args[6].read_text()+' ')
        with pytest.raises(ValueError,match='complete execution report'): repair.preview(db,*args)


@pytest.mark.parametrize('response',['{}','{"calc.py":"def net(x,y): return x+y\\n"}','{"tests/test_calc.py":"pass"}'])
def test_invalid_or_unchanged_draft_stops(tmp_path,monkeypatch,response):
    args,_=inputs(tmp_path,monkeypatch)
    async def fake(*a,**kw): return response
    monkeypatch.setattr(repair,'complete',fake)
    with SessionLocal() as db:
        result=asyncio.run(repair.repair(db,*args,approval=repair.preview(db,*args)['fingerprint'],output=tmp_path/'repair'))
    assert result['status']=='stopped' and not (tmp_path/'repair/specification.json').exists()


def test_model_change_during_call_stops(tmp_path,monkeypatch):
    args,_=inputs(tmp_path,monkeypatch)
    async def fake(*a,**kw):
        with SessionLocal() as db:
            db.get(AIProfile,args[10]).model='changed';db.commit()
        return '{"calc.py":"def net(x,y): return x-y"}'
    monkeypatch.setattr(repair,'complete',fake)
    with SessionLocal() as db:
        result=asyncio.run(repair.repair(db,*args,approval=repair.preview(db,*args)['fingerprint'],output=tmp_path/'repair'))
    assert result['status']=='stopped' and not (tmp_path/'repair/specification.json').exists()

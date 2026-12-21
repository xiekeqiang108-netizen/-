import asyncio
import subprocess
import pytest
from app import paired_cycle as cycle, paired_repair as repair, paired_execution as execution
from app.db import SessionLocal
from test_paired_repair import inputs


def setup(tmp, monkeypatch, limit=2):
    args,_=inputs(tmp,monkeypatch)
    root=tmp/'cycle'
    with SessionLocal() as db:
        cycle.start(db,args,root,repair.preview(db,*args)['fingerprint'],limit)
    return root,args


def test_repair_retest_budget(tmp_path,monkeypatch):
    root,args=setup(tmp_path,monkeypatch,1)
    calls=[]
    async def fake(*a,**kw):
        calls.append(1); return '{"calc.py":"def net(x,y): return x-y"}'
    monkeypatch.setattr(repair,'complete',fake)
    monkeypatch.setattr(execution,'run_bounded',lambda cmd,**kw:subprocess.CompletedProcess(cmd,1,'AssertionError',''))
    with SessionLocal() as db:
        p=cycle.preview(db,root)
        with pytest.raises(ValueError): asyncio.run(cycle.next_draft(db,root,'bad'))
        assert asyncio.run(cycle.next_draft(db,root,p['fingerprint']))['status']=='awaiting_retest'
        with pytest.raises(ValueError): asyncio.run(cycle.next_draft(db,root,p['fingerprint']))
        token=cycle.preview_retest(db,root)['fingerprint']
        with pytest.raises(ValueError): cycle.retest(db,root,'bad')
        state=cycle.retest(db,root,token)
        assert state['status']=='budget_exhausted' and state['attempts']==1
        with pytest.raises(ValueError): cycle.preview(db,root)
    assert len(calls)==1 and (args[3]/'A/calc.py').exists()


def test_interrupt_consumes_budget(tmp_path,monkeypatch):
    root,_=setup(tmp_path,monkeypatch)
    async def fake(*a,**kw): raise KeyboardInterrupt()
    monkeypatch.setattr(repair,'complete',fake)
    with SessionLocal() as db:
        with pytest.raises(KeyboardInterrupt): asyncio.run(cycle.next_draft(db,root,cycle.preview(db,root)['fingerprint']))
        assert cycle.load(root)['attempts']==1
        assert cycle.load(root)['status']=='attempting'
        with pytest.raises(ValueError): cycle.preview(db,root)


def test_draft_tampering_blocks_retest(tmp_path,monkeypatch):
    root,_=setup(tmp_path,monkeypatch)
    async def fake(*a,**kw): return '{"calc.py":"def net(x,y): return x-y"}'
    monkeypatch.setattr(repair,'complete',fake)
    with SessionLocal() as db:
        asyncio.run(cycle.next_draft(db,root,cycle.preview(db,root)['fingerprint']))
        p=root/'round-01/draft/report.json';p.write_text(p.read_text()+' ')
        with pytest.raises(ValueError,match='evidence changed'): cycle.preview_retest(db,root)


def test_next_round_uses_latest_report_and_stops_on_reported_pass(tmp_path,monkeypatch):
    root,args=setup(tmp_path,monkeypatch,2)
    sources=[]
    async def fake(p,messages,**kw):
        import json
        sources.append(json.loads(messages[-1]['content'])['editable_source']['calc.py'])
        return json.dumps({'calc.py': 'def net(x,y): return x-y\n' if len(sources)==1 else 'def net(x,y): return x-y+0\n'})
    monkeypatch.setattr(repair,'complete',fake)
    monkeypatch.setattr(execution,'run_bounded',lambda cmd,**kw:subprocess.CompletedProcess(cmd,1,'AssertionError',''))
    with SessionLocal() as db:
        asyncio.run(cycle.next_draft(db,root,cycle.preview(db,root)['fingerprint']))
        s=cycle.retest(db,root,cycle.preview_retest(db,root)['fingerprint'])
        assert s['status']=='ready' and 'round-01' in s['args'][6]
        asyncio.run(cycle.next_draft(db,root,cycle.preview(db,root)['fingerprint']))
        monkeypatch.setattr(execution,'run_bounded',lambda cmd,**kw:subprocess.CompletedProcess(cmd,0,'passed',''))
        s=cycle.retest(db,root,cycle.preview_retest(db,root)['fingerprint'])
        assert s['status']=='reported_pass_not_verified' and s['trusted_scoring'] is False and not s['production_ready']
        with pytest.raises(ValueError): cycle.preview(db,root)
    assert 'return x-y' in sources[1]

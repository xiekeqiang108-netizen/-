import asyncio,json
import pytest
from app import paired_generation as gen, paired_workspace as pair
from app.db import SessionLocal
from app.models import AIProfile
from app.knowledge import Knowledge
from test_paired_workspace import fixture
from test_knowledge_experiment import setup


def inputs(tmp_path):
    p,h,s=fixture(tmp_path)
    pid,profile,kid,_,_=setup('Subtract refunds from gross amounts.')
    return p,h,pid,profile,kid,s['editable'],'Fix net calculation and helper value.'


def test_generation_to_workspace(tmp_path,monkeypatch):
    args=inputs(tmp_path); calls=[]
    async def fake(p,messages,**kwargs):
        body=json.loads(messages[-1]['content']); calls.append(body)
        assert set(body['editable_source'])=={'calc.py','helper.py'}
        return json.dumps({'calc.py':'def net(x,y): return x-y\n','helper.py':'x=2\n'})
    monkeypatch.setattr(gen,'complete',fake)
    with SessionLocal() as db:
        plan=gen.preview(db,*args); out=tmp_path/'draft'
        with pytest.raises(ValueError): asyncio.run(gen.generate(db,*args,'0'*64,out))
        assert not calls and not out.exists()
        r=asyncio.run(gen.generate(db,*args,plan['fingerprint'],out))
        assert r['status']=='draft_not_tested' and len(calls)==2
        assert 'reference_knowledge' not in calls[0] and 'reference_knowledge' in calls[1]
        assert calls[0]['editable_source']==calls[1]['editable_source']
        spec=json.loads((out/'specification.json').read_text()); dest=tmp_path/'pair'
        pair.prepare(args[0],args[1],spec,dest,r['workspace_preview']['fingerprint'])
        assert (dest/'B/helper.py').read_text()=='x=2\n'
        assert pair.verify(args[0],args[1],spec,dest,r['workspace_preview']['fingerprint'])['status']=='verified_not_tested'

@pytest.mark.parametrize('raw',['{"tests/test_calc.py":"pass"}','{"calc.py":"def broken(:"}','{"calc.py":"pass","calc.py":"pass"}'])
def test_reject_invalid_output(tmp_path,monkeypatch,raw):
    args=inputs(tmp_path); calls=[]
    async def fake(*a,**kw): calls.append(1); return raw
    monkeypatch.setattr(gen,'complete',fake)
    with SessionLocal() as db:
        out=tmp_path/'draft'; r=asyncio.run(gen.generate(db,*args,gen.preview(db,*args)['fingerprint'],out))
    assert r['status']=='stopped' and len(calls)==1 and not (out/'specification.json').exists()


def test_model_change_blocks_next_arm(tmp_path,monkeypatch):
    args=inputs(tmp_path); calls=[]
    async def fake(*a,**kw):
        calls.append(1)
        with SessionLocal() as db:
            db.get(AIProfile,args[3]).model='changed'; db.commit()
        return '{}'
    monkeypatch.setattr(gen,'complete',fake)
    with SessionLocal() as db:
        out=tmp_path/'draft'; r=asyncio.run(gen.generate(db,*args,gen.preview(db,*args)['fingerprint'],out))
    assert r['status']=='stopped' and len(calls)==1 and not (out/'specification.json').exists()


def test_revocation_before_call(tmp_path,monkeypatch):
    args=inputs(tmp_path)
    with SessionLocal() as db:
        plan=gen.preview(db,*args)
        db.get(Knowledge,args[4]).status='revoked';db.commit()
        with pytest.raises(ValueError): asyncio.run(gen.generate(db,*args,plan['fingerprint'],tmp_path/'draft'))
    assert not (tmp_path/'draft').exists()

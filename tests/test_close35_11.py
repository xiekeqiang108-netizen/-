import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from app import main
from app.db import SessionLocal, engine
from app.models import AuditLog, Requirement
from app.udf25 import local_repair_model as local
from test_project_import import archive, upload
from test_v26 import new_project, client


def fail_audit(session, *_):
    if any(isinstance(row, AuditLog) for row in session.new):
        raise RuntimeError('audit interrupted')


def test_requirement_rollback_and_retry():
    pid = new_project()
    data = dict(code='REQ-11',title='private synthetic title')
    with SessionLocal() as db:
        event.listen(db,'before_flush',fail_audit)
        with pytest.raises(RuntimeError,match='audit interrupted'):
            main.add_requirement(pid,main.RequirementIn(**data),db)
    url = f'/api/projects/{pid}/requirements'
    assert client.get(url).json()==[]
    assert client.post(url,json=data).status_code==200
    response=client.post(url,json=data)
    assert response.status_code==409 and data['title'] not in response.text
    assert len(client.get(url).json())==1
    with SessionLocal() as db:
        rows=db.scalars(select(AuditLog).where(AuditLog.action=='requirement.created',
            AuditLog.detail.like(f'project={pid} %'))).all()
        assert len(rows)==1 and data['title'] not in rows[0].detail


def test_foreign_keys_and_parameters():
    with engine.connect() as a, engine.connect() as b:
        assert all(c.exec_driver_sql('PRAGMA foreign_keys').scalar()==1 for c in [a,b])
    with SessionLocal() as db:
        db.add(Requirement(project_id=-11111,code='BAD',title='must-hide-title'))
        with pytest.raises(IntegrityError) as exc:
            db.flush()
        assert 'FOREIGN KEY' in str(exc.value) and 'must-hide-title' not in str(exc.value)
        db.rollback()


def test_atomic_legacy_proposal():
    pid = new_project()
    with SessionLocal() as db:
        row = main.ExecutionProposal(project_id=pid,title='sample',patch_text='placeholder')
        db.add(row)
        db.commit()
        key=row.id
    decision=main.ProposalDecision(approved=False,decision_note='synthetic private note')
    with SessionLocal() as db:
        event.listen(db,'before_flush',fail_audit)
        with pytest.raises(RuntimeError,match='audit interrupted'):
            main.v20_decide_proposal(pid,key,decision,db)
    barrier=Barrier(2,timeout=10)
    def attempt(_):
        with SessionLocal() as db:
            execute=db.execute
            def synchronized(stmt,*args,**kwargs):
                if getattr(stmt,'is_update',False):
                    barrier.wait()
                return execute(stmt,*args,**kwargs)
            db.execute=synchronized
            try:
                main.v20_decide_proposal(pid,key,decision,db)
                return 200
            except HTTPException as e:
                return e.status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt,range(2)))==[200,409]
    with SessionLocal() as db:
        rows=db.scalars(select(AuditLog).where(AuditLog.target==str(key),
            AuditLog.action=='v20.proposal_rejected')).all()
        assert len(rows)==1 and decision.decision_note not in rows[0].detail
        assert db.get(main.ExecutionProposal,key).status=='rejected'


@pytest.mark.parametrize('name,content,reason',[
    ('helper.py','value=1',None),('start.sh','echo test','unsupported'),
    ('readme.txt','a'*1100000,'oversized')],ids=['helper','unsupported','oversized'])
def test_stage_compatibility(name,content,reason):
    raw=archive([('main.py','print(1)'),(name,content)])
    preview=upload('import-preview',raw,'check-'+uuid4().hex).json()
    assert preview['coverage']['python_analyzed']==(2 if reason is None else 1)
    check=preview['workspace_check']
    assert check['compatible']==(reason is None)
    if reason:
        assert name in check[reason]
    assert name in preview['plan']['selected_sha256']


def test_local_channel_before_network(monkeypatch):
    monkeypatch.setattr(local.httpx,'AsyncClient',lambda **kw: pytest.fail('unexpected network'))
    with pytest.raises(ValueError,match='sensitive'):
        asyncio.run(local.request_model({'model':'local:7b','num_ctx':8192},
            [{'role':'user','content':'sk-'+'z'*30}]))


def test_local_reply_blocked(monkeypatch):
    import httpx
    class Reply:
        headers={}
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        def raise_for_status(self): pass
        async def aiter_raw(self,**kw):
            yield b'{"message":{"content":"sk-'+b'z'*30+b'"}}'
    class Mock(Reply):
        def __init__(self,**kw): pass
        def stream(self,*args,**kw): return Reply()
    monkeypatch.setattr(httpx,'AsyncClient',Mock)
    with pytest.raises(ValueError,match='sensitive'):
        asyncio.run(local.request_model({'model':'local:7b','num_ctx':8192},[]))


def test_build_identity():
    assert client.get('/api/health').json()['build']==main.BUILD
    assert 'V4.0' not in client.get('/').text

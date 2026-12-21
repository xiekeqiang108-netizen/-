from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import pytest
from sqlalchemy import select
from fastapi import HTTPException
from app.db import SessionLocal, ROOT
from app.models import Project, AuditLog
from app import main, knowledge
from test_v26 import new_project, client
from test_project_import import upload, archive


def draft(pid, **kw):
    data = dict(kind='practice', title=uuid4().hex, body='review', source='manual', global_scope=True)
    return client.post(f'/api/projects/{pid}/knowledge', json={**data, **kw}).json()['id']


def test_global_revision_visibility():
    a,b = new_project(), new_project()
    base = f'/api/projects/{a}/knowledge'
    other = f'/api/projects/{b}/knowledge'
    k = draft(a)
    assert k not in [r['id'] for r in client.get(other).json()]
    assert client.post(f'{other}/{k}/decision?approved=true').status_code == 404
    assert client.post(f'{base}/{k}/decision?approved=true').status_code == 200
    assert k in client.get(other+'/context').json()['ids']
    revision = draft(a, previous_id=k)
    assert client.post(f'{other}/{revision}/decision?approved=false').status_code == 404
    assert client.post(f'{base}/{revision}/decision?approved=true').status_code == 200
    ids = client.get(other+'/context').json()['ids']
    assert revision in ids and k not in ids


@pytest.mark.parametrize('kind',['knowledge','change'])
def test_simultaneous_decisions(kind):
    pid = new_project()
    if kind == 'knowledge':
        key = draft(pid)
        target = str(key)
    else:
        target = uuid4().hex
        key = client.post(f'/api/projects/{pid}/change-requests',json=dict(code=target,title='change',reason='review')).json()['id']
    gate = Barrier(2, timeout=10)

    def decide(approve):
        with SessionLocal() as db:
            execute = db.execute
            def synchronized(stmt,*args,**kwargs):
                if getattr(stmt,'is_update',False):
                    gate.wait()
                return execute(stmt,*args,**kwargs)
            db.execute = synchronized
            try:
                if kind == 'knowledge':
                    knowledge.decide(pid,key,approve,db)
                else:
                    main.decide_change_request(pid,key,approve,db=db)
                return 200
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(decide,[True,False])) == [200,409]
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.target==target,AuditLog.action.in_(
            ['knowledge.decision'] if kind=='knowledge' else ['change_request.approved','change_request.rejected']))).all()
        assert len(logs)==1 and f'project={pid}' in logs[0].detail


def test_import_directory_cannot_supply_source():
    slug = 'review-'+uuid4().hex
    raw = archive([('main.py','value=1')])
    token = upload('import-preview',raw,slug).json()['approval_fingerprint']
    pid = upload('register',raw,slug,token).json()['project_id']
    root = ROOT/'projects'/slug
    root.mkdir(parents=True)
    (root/'main.py').write_text('value=2')
    with SessionLocal() as db:
        db.get(Project,pid).status='active'
        db.commit()
    assert client.post(f'/api/v93/projects/{pid}/source-context/preview',json={'files':['main.py']}).status_code==409


def test_legacy_unowned_draft_is_quarantined():
    pid = new_project()
    with SessionLocal() as db:
        row = knowledge.Knowledge(project_id=None,kind='practice',title='legacy',body='old',source='manual',status='draft')
        db.add(row)
        db.commit()
        kid = row.id
    path = f'/api/projects/{pid}/knowledge'
    assert kid not in [x['id'] for x in client.get(path).json()]
    assert client.post(f'{path}/{kid}/decision?approved=true').status_code == 404


def test_audit_failure_rolls_back_approval():
    from sqlalchemy import event
    pid = new_project()
    kid = draft(pid)

    def refuse_audit(session, *args):
        if any(isinstance(x, AuditLog) for x in session.new):
            raise RuntimeError('audit unavailable')

    with SessionLocal() as db:
        event.listen(db, 'before_flush', refuse_audit)
        with pytest.raises(RuntimeError, match='audit unavailable'):
            knowledge.decide(pid,kid,True,db)
        db.rollback()
    with SessionLocal() as db:
        item = db.get(knowledge.Knowledge,kid)
        assert item.status == 'global_draft' and item.project_id == pid

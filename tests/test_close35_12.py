from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event, select

from app import main, interview
from app.db import SessionLocal, ROOT
from app.models import AuditLog, Project, Task, TaskDependency, ProjectModule
from test_v20 import client, project_and_profile
from test_v26 import new_project


def interrupt(session, *_):
    if any(isinstance(x, AuditLog) for x in session.new):
        raise RuntimeError("audit stopped")


def test_new_project_audit_before_files():
    name = 'sample-'+uuid4().hex
    with SessionLocal() as db:
        event.listen(db,'before_flush',interrupt)
        with pytest.raises(RuntimeError,match='audit stopped'):
            main.create_project(main.ProjectIn(name=name,slug=name),db)
        assert not db.scalar(select(Project).where(Project.slug==name))
    assert not (ROOT/'projects'/name).exists()


@pytest.mark.parametrize('kind',['task','module','interview','decision','change','setting'])
def test_write_rollback(kind):
    pid=new_project()
    actions={
        'task':(main.add_task, main.TaskIn(code='T01',title='example'),Task),
        'module':(main.create_module, main.ModuleIn(code='M01',name='example'),ProjectModule),
        'interview':(interview.create, interview.Input(brief='example'),interview.Interview),
        'decision':(main.add_decision, main.DecisionIn(title='example'),main.Decision),
        'change':(main.create_change_request,main.ChangeRequestIn(code='C01',title='example',reason='sample'),main.ChangeRequest),
        'setting':(main.set_project_setting,main.SettingIn(key='runtime.mode',value='local'),main.ProjectSetting)}
    fn,body,model=actions[kind]
    with SessionLocal() as db:
        event.listen(db,'before_flush',interrupt)
        with pytest.raises(RuntimeError,match='audit stopped'):
            fn(pid,body,db)
    with SessionLocal() as db:
        assert not db.scalar(select(model).where(model.project_id==pid))


def test_interview_audit_failure_and_retry():
    pid=new_project()
    with SessionLocal() as db:
        row=interview.create(pid,interview.Input(brief='example'),db)
        event.listen(db,'before_flush',interrupt)
        with pytest.raises(RuntimeError):
            interview.decide(pid,row['id'],interview.Decision(fingerprint=row['fingerprint'],approved=False),db)
        assert db.get(interview.Interview,row['id']).state=='draft'
    url=f"/api/v33/projects/{pid}/interviews/{row['id']}/decision"
    assert [client.post(url,json=dict(fingerprint=row['fingerprint'],approved=False)).status_code for _ in range(2)]==[200,409]


def test_change_note_body():
    pid=new_project()
    base=f'/api/projects/{pid}/change-requests'
    key=client.post(base,json=dict(code='C12',title='subject',reason='fixture')).json()['id']
    url=f'{base}/{key}/decision?approved=true'
    note='private test note 12'
    result=client.post(url,json={'decision_note':note})
    assert result.status_code==200 and result.json()['decision_note']==note
    with SessionLocal() as db:
        logs=db.scalars(select(AuditLog).where(AuditLog.action=='change_request.approved',AuditLog.target=='C12')).all()
        assert len(logs)==1 and note not in logs[0].detail


def test_concurrent_dependency_cycle():
    base=f'/api/projects/{new_project()}'
    a,b=[client.post(base+'/tasks',json=dict(code=c,title='task')).json()['id'] for c in ('T01','T02')]
    sync=Barrier(2,timeout=10)
    def add(pair):
        from fastapi import HTTPException
        with SessionLocal() as db:
            sync.wait()
            try:
                main.add_task_dependency(int(base.split('/')[-1]),pair[0],main.DependencyIn(depends_on_task_id=pair[1]),db)
                return 200
            except HTTPException as e:
                return e.status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(add,[(a,b),(b,a)]))==[200,400]
    assert len(client.get(base+'/task-dependencies').json())==1


def test_template_roundtrip_and_cross_scope():
    pid=new_project()
    base=f'/api/projects/{pid}'
    mod=client.post(base+'/modules',json=dict(code='AAA',name='unit')).json()['id']
    path=base+'/tasks'
    task=dict(code='T01',title='item',module_id=mod)
    first=client.post(path,json=task).json()['id']
    assert client.post(path,json=task).status_code==409
    other=client.post(f'/api/projects/{new_project()}/tasks',json=dict(code='T99',title='unrelated')).json()['id']
    with SessionLocal() as db:
        db.add(TaskDependency(task_id=first,depends_on_task_id=other))
        db.commit()
        try:
            assert client.get(base+'/task-dependencies').json()==[]
            client.put(base+'/settings',json=dict(key='api.key',value='dummy'))
            template=client.get(base+'/template-export').json()
            assert not template['dependencies'] and 'api.key' not in template['settings']
        finally:
            db.delete(db.scalar(select(TaskDependency).where(TaskDependency.task_id==first)))
            db.commit()
    result=client.post('/api/projects/template-import',json=template)
    assert result.status_code==200,result.text
    imported=f"/api/projects/{result.json()['id']}"
    assert client.get(imported+'/tasks').json()[0]['module_id']==client.get(imported+'/modules').json()[0]['id']


@pytest.mark.parametrize('problem',['cycle','reference','duplicate','credential'])
def test_template_rejected_before_writes(problem):
    name='reject-'+uuid4().hex
    data=dict(template_schema_version=1,project=dict(name=name),tasks=[
        dict(code='T01',title='first'),dict(code='T02',title='second')])
    if problem=='cycle':
        data['dependencies']=[dict(task_code='T01',depends_on_code='T02'),dict(task_code='T02',depends_on_code='T01')]
    if problem=='reference':
        data['tasks'][0]['module_code']='missing'
    if problem=='duplicate':
        data['tasks'][1]['code']='T01'
    if problem=='credential':
        data['settings']={'api_key':'dummy'}
    assert client.post('/api/projects/template-import',json=data).status_code==422
    assert not (ROOT/'projects'/(name+'-import')).exists()
    with SessionLocal() as db:
        assert not db.scalar(select(Project).where(Project.name==name+' Import'))


def test_model_error_not_copied_to_audit(monkeypatch):
    project,profile=project_and_profile()
    sentinel='private model error '+uuid4().hex
    async def fail(*args):
        raise RuntimeError(sentinel)
    monkeypatch.setattr(main,'_call_ai',fail)
    res=client.post(f"/api/projects/{project['id']}/ai/prd",json=dict(profile_id=profile,input_text='sample project description'))
    assert res.status_code==502 and sentinel not in res.text
    assert sentinel not in client.get('/api/logs').text


def test_change_content_changed_during_request():
    from fastapi import HTTPException
    pid = new_project()
    row = client.post(f'/api/projects/{pid}/change-requests',
                      json=dict(code='C99',title='before',reason='sample')).json()
    with SessionLocal() as first, SessionLocal() as second:
        cached=first.get(main.ChangeRequest,row['id'])
        second.get(main.ChangeRequest,row['id']).title='after'
        second.commit()
        assert cached.title=='before'
        with pytest.raises(HTTPException) as exc:
            main.decide_change_request(pid,row['id'],True,db=first)
        assert exc.value.status_code==409
        first.refresh(cached)
        assert cached.status=='pending' and cached.title=='after'


def test_workflow_creation_is_atomic():
    pid=new_project()
    with SessionLocal() as db:
        event.listen(db,'before_flush',interrupt)
        with pytest.raises(RuntimeError,match='audit stopped'):
            main.v20_create_workflow(pid,main.WorkflowCreate(title='sample',input_text='sample input for test'),db)
    with SessionLocal() as db:
        assert db.scalar(select(main.WorkflowRun).where(main.WorkflowRun.project_id==pid)) is None
        assert not db.connection().exec_driver_sql('PRAGMA foreign_key_check').fetchall()

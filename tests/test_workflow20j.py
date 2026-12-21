import json
import pytest
from sqlalchemy import select
from app import main
from app.db import SessionLocal
from app.models import AIProfile,Task,TaskDependency
from app.v15_models import ProjectArtifact
from test_v20 import client,project_and_profile
from test_v94 import fixture


def item(code,deps):
    return dict(code=code,title='Work '+code,description='description',priority='medium',acceptance='check '+code,depends_on=deps)


def draft(tasks):
    pid=project_and_profile()[0]['id']
    with SessionLocal() as db:
        a=ProjectArtifact(project_id=pid,artifact_type='tasks',title='plan',content=json.dumps(dict(tasks=tasks)))
        db.add(a)
        db.commit()
        return pid,a.id,f'/api/projects/{pid}/artifacts/{a.id}'


@pytest.mark.parametrize('tasks',[[item('A',['B'])],[item('A',['A'])],[item('A',['B']),item('B',['A'])],
                                   [item('A',[]),item('a',[])],[item('A',[]),item('B',['A','A'])],[]])
def test_invalid_graph(tasks):
    _,_,path=draft(tasks)
    assert client.get(path+'/task-plan').status_code==422


def test_two_stage_import():
    pid,aid,path=draft([item('B',['A']),item('A',[]),item('C',['A'])])
    route=path+'/task-plan'
    plan=client.get(route).json()
    assert plan['levels']==[['A'],['B','C']]
    approval=dict(approved=True,fingerprint=plan['fingerprint'])
    assert client.post(route,json=approval).status_code==409
    assert client.post(path+'/decision',json=dict(approved=True)).status_code==409
    assert client.post(path+'/decision',json=dict(approved=True,task_fingerprint=plan['fingerprint'])).status_code==200
    assert client.post(route,json=approval).status_code==409
    approval['fingerprint']=client.get(route).json()['fingerprint']
    assert client.post(route,json=approval).json()==dict(created=3,dependencies=2,execution_allowed=False)
    assert client.post(route,json=approval).status_code==409
    with SessionLocal() as db:
        rows=db.scalars(select(Task).where(Task.project_id==pid)).all()
        assert len(rows)==3 and all(t.status=='todo' and 'check '+t.code in t.description for t in rows)
        links=db.scalars(select(TaskDependency).where(TaskDependency.task_id.in_([t.id for t in rows]))).all()
        assert len(links)==2 and all(db.get(Task,l.depends_on_task_id).code=='A' for l in links)


def test_changed_after_approval():
    pid,aid,path=draft([item('A',[])])
    route=path+'/task-plan'
    fp=client.get(route).json()['fingerprint']
    assert client.post(path+'/decision',json=dict(approved=True,task_fingerprint=fp)).status_code==200
    with SessionLocal() as db:
        db.get(ProjectArtifact,aid).content=json.dumps(dict(tasks=[item('B',[])]))
        db.commit()
    assert client.get(route).status_code==409


@pytest.mark.parametrize('mode',['cycle','same_files','profile','log'])
def test_repair_halts(monkeypatch,mode):
    pid,author,root,rid,base,patch=fixture(monkeypatch)
    original=main.manifest(root)
    calls=[]
    async def fix(*args):
        calls.append(1)
        change=patch('bool(title.strip())')
        if mode=='cycle' and len(calls)==1:
            change=patch('len(title)<=68')
        elif mode=='same_files':
            change=change.replace('@@ -1,2 +1,2 @@','@@ -1,2 +1,2 @@ heading')
        elif mode in ('profile','log'):
            with SessionLocal() as db:
                if mode=='profile':
                    db.get(AIProfile,author).model='different'
                else:
                    db.scalar(select(main.TestRun).where(main.TestRun.proposal_id==rid)).output='changed'
                db.commit()
        return json.dumps(dict(analysis='demo',patch_text=change))
    monkeypatch.setattr(main,'_call_ai',fix)
    url=f'{base}/{rid}/repair'
    body=dict(approved=True,profile_id=author,max_attempts=3)
    r=client.post(url,json=body)
    assert r.status_code==200,r.text
    a=r.json()['attempts'][-1]
    assert a['status']=='error' and len(calls)==(2 if mode=='cycle' else 1)
    report=json.loads(a['report'])
    assert report['reason']==dict(cycle='repeated_patch',same_files='repeated_workspace',profile='stale_evidence',log='stale_evidence')[mode]
    assert report['elapsed_ms']>=0 and report['reserved_micros'] is None
    assert client.post(url,json=body).status_code==409
    assert main.manifest(root)==original


def test_strict_repair():
    for value in (True,4,'3',0):
        assert client.post('/api/projects/1/v2/proposals/1/repair',json=dict(approved=True,profile_id=1,max_attempts=value)).status_code==422


@pytest.mark.parametrize('residue,marker,expected',[(False,True,True),(True,True,False),(False,False,False)])
def test_container_proof(monkeypatch,tmp_path,residue,marker,expected):
    import subprocess
    from scripts import docker_check20 as probe
    cleaned=[]
    def run(cmd,**kwargs):
        assert '--pull=never' in cmd and cmd[cmd.index('--network')+1]=='none'
        if kwargs['timeout']==10:
            raise subprocess.TimeoutExpired(cmd,10,output='UDF_ISOLATED' if marker else '')
        return subprocess.CompletedProcess(cmd,0,'UDF_ISOLATED')
    monkeypatch.setattr(probe,'run_bounded',run)
    monkeypatch.setattr(probe,'cleanup_test_container',lambda cmd:cleaned.append(cmd[cmd.index('--name')+1]))
    monkeypatch.setattr(probe,'gone',lambda name:not residue or name not in cleaned)
    assert probe.probe(tmp_path,'fake')['verified'] is expected
    assert len(cleaned)==1

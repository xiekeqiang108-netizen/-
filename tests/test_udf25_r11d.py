import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy.orm import Session
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.udf25 import revision_merge as rm, independent_acceptance as ia
from test_udf25_r10e import setup,draft,save
from test_udf25_r11c import proposal
from test_import_issue_review import approve,body
from test_udf25_r08d import freeze,evidence
from test_udf25_r08b import toggle
from test_v20 import client


def fixture():
    pid,i,url=setup();d=draft(url,'# TODO main\nprint(1)\n')
    d['paths'].append('core.py');d['files'].append({'path':'core.py','content':'# TODO core\ndef f(): return 1\n'})
    d['context_fingerprint']=client.post(url+'/context',json={'paths':d['paths']}).json()['context_fingerprint']
    orig=save(url,d);h=client.post(url+'/integration/handoff/confirm',json=proposal(url));assert h.status_code==200,h.text
    target=h.json()['handoff']['imported_project_id'];base=f'/api/project-inspection/projects/{target}'
    p=client.get(base+'/issues-preview').json();assert client.post(base+'/issues',json={'fingerprint':p['approval_fingerprint']}).status_code==200
    issues={x['path']:x['issue_id'] for x in p['plan']['issues'] if x['code']=='TODO_COMMENT_REVIEW'}
    assert {'main.py','core.py'}<=set(issues),issues
    routes={}
    for file,issue in issues.items():
        assert approve(base+'/issue-reviews/'+issue,body()).status_code==200
        route=base+'/remediation-tasks/'+issue;p=client.get(route+'/preview').json()
        assert client.post(route,json={'fingerprint':p['approval_fingerprint']}).status_code==200
        freeze(route+'/independent-acceptance',[dict(id='S1',kind='python_syntax',path=file,requirement='Python syntax'),dict(id='B1',kind='business_test',requirement='Verify business behavior')]);routes[file]=route
    return pid,i,url,orig['revision'],issues,routes


def repair(route,path,content,parent=None,register=True):
    base=route+('/repair-iteration' if parent else '/repair-draft');x={'paths':[path]}
    if parent:x['parent_revision']=parent
    p=client.post(base+'/context',json=x);assert p.status_code==200,p.text
    c=p.json();d={**x,'context_fingerprint':c['context_fingerprint'],'diagnosis':'manual fixture repair','edits':[dict(path=path,before_sha256=c['context']['files'][0]['before_sha256'],content=content)]}
    p=client.post(base+'/preview',json=d);assert p.status_code==200,p.text
    r=client.post(base+'/save',json={**d,'approval':p.json()['approval'],'confirmed':True});assert r.status_code==200,r.text
    if register:evidence(route+'/independent-acceptance')
    return r.json()['revision']


def request(issue,parent,fix):return dict(issue=issue,parent_revision=parent,repair_revision=fix)

def preview(url,b):
    r=client.post(url+'/revisions/preview',json=b);assert r.status_code==200,r.text
    return {**b,'fingerprint':r.json()['fingerprint'],'confirmed':True}

def merge(url,b):
    r=client.post(url+'/revisions/confirm',json=preview(url,b));assert r.status_code==200,r.text
    return r.json()['record']['revision']


def files(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:return {n:z.read(n) for n in z.namelist()}


def test_cumulative_disjoint_and_same_task_iteration():
    _,_,url,orig,issues,routes=fixture();original=client.get(url+'/download').content
    a=repair(routes['main.py'],'main.py','print(2)\n');v1=merge(url,request(issues['main.py'],orig,a))
    b=repair(routes['core.py'],'core.py','def f(): return 3\n');v2=merge(url,request(issues['core.py'],v1,b))
    c=repair(routes['main.py'],'main.py','print(4)\n',parent=a);v3=merge(url,request(issues['main.py'],v2,c))
    status=client.get(url+'/revisions').json();assert status['head']==v3 and len(status['history'])==3
    assert not status['production_ready'] and not status['acceptance_allowed']
    f=files(client.get(url+'/revisions/'+v3).content);assert f['main.py']==b'print(4)\n' and f['core.py']==b'def f(): return 3\n'
    assert f['requirements.txt']==files(original)['requirements.txt']
    assert client.get(url+'/download').content==original==client.get(url+'/revisions/'+orig).content
    assert files(client.get(url+'/revisions/'+v1).content)['core.py']==files(original)['core.py']
    assert files(client.get(url+'/revisions/'+v2).content)['main.py']==b'print(2)\n'
    assert status['stale_source_issues']==[]


def test_overlap_and_stale_parent():
    _,_,url,orig,issues,routes=fixture();a=repair(routes['main.py'],'main.py','print(2)\n');b=repair(routes['core.py'],'main.py','print(3)\n')
    old=preview(url,request(issues['core.py'],orig,b));v1=merge(url,request(issues['main.py'],orig,a))
    assert client.post(url+'/revisions/confirm',json=old).status_code==409
    r=client.post(url+'/revisions/preview',json=request(issues['core.py'],v1,b));assert r.status_code==409 and '冲突' in r.text
    assert client.get(url+'/revisions').json()['head']==v1


def test_evidence_required_epoch_and_stale_repair():
    _,_,url,orig,issues,routes=fixture();route=routes['main.py'];a=repair(route,'main.py','print(2)\n',register=False);b=request(issues['main.py'],orig,a)
    assert client.post(url+'/revisions/preview',json=b).status_code==409
    evidence(route+'/independent-acceptance');old=preview(url,b)
    assert toggle(route,'pause').status_code==200
    assert client.post(url+'/revisions/confirm',json=old).status_code==409
    assert toggle(route,'resume').status_code==200
    assert client.post(url+'/revisions/confirm',json=old).status_code==409
    evidence(route+'/independent-acceptance');old=preview(url,b)
    repair(route,'main.py','print(5)\n',parent=a)
    assert client.post(url+'/revisions/confirm',json=old).status_code==409


def test_concurrent_cross_project_and_history_tamper():
    pid,i,url,orig,issues,routes=fixture();a=repair(routes['main.py'],'main.py','print(2)\n');b=preview(url,request(issues['main.py'],orig,a))
    _,_,other,_,_,_=fixture();assert client.post(other+'/revisions/confirm',json=b).status_code in (404,409)
    assert TestClient(app).get(url+'/revisions').status_code==401
    with ThreadPoolExecutor(2) as p: statuses=list(p.map(lambda _:client.post(url+'/revisions/confirm',json=b).status_code,range(2)))
    assert sorted(statuses)==[200,409]
    with SessionLocal() as db:db.get(rm.Revision,(pid,i['id'],1)).snapshot=b'bad';db.commit()
    assert client.get(url+'/revisions').status_code==409
    with SessionLocal() as db:db.delete(db.get(rm.Revision,(pid,i['id'],1)));db.commit()
    assert client.get(url+'/revisions').status_code==409


def test_atomic_rollback_and_no_execution(monkeypatch,tmp_path):
    pid,i,url,orig,issues,routes=fixture();marker=tmp_path/'never';a=repair(routes['main.py'],'main.py',f'open({str(marker)!r}, "w").write("bad")\n');b=preview(url,request(issues['main.py'],orig,a))
    commit=Session.commit
    def fail(self):
        if any(isinstance(x,rm.Revision) for x in self.new):raise rm.IntegrityError('synthetic',{},Exception('rollback'))
        return commit(self)
    monkeypatch.setattr(Session,'commit',fail);assert client.post(url+'/revisions/confirm',json=b).status_code==409
    assert client.get(url+'/revisions').json()['history']==[]
    monkeypatch.setattr(Session,'commit',commit);assert client.post(url+'/revisions/confirm',json=b).status_code==200
    assert not marker.exists()


def test_static_history_missing_blocks_download():
    _,_,url,orig,issues,routes=fixture();a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a))
    target=client.get(url+'/revisions').json()['imported_project_id']
    with SessionLocal() as db:
        row=db.query(ia.StaticEvidence).filter_by(project_id=target,issue=issues['main.py']).one();db.delete(row);db.commit()
    assert client.get(url+'/revisions/'+v).status_code==409


def test_prior_static_predicate_preserved():
    # The first task requires the other file to remain at its original hash.
    # Use a separate fixture with the protected path in the first plan, rather
    # than changing a frozen plan after approval.
    _,_,url=setup();d=draft(url,'# TODO main\nprint(1)\n')
    d['paths'].append('core.py');d['files'].append({'path':'core.py','content':'# TODO core\ndef f(): return 1\n'})
    d['context_fingerprint']=client.post(url+'/context',json={'paths':d['paths']}).json()['context_fingerprint']
    orig=save(url,d)['revision'];h=client.post(url+'/integration/handoff/confirm',json=proposal(url)).json()['handoff'];base=f'/api/project-inspection/projects/{h["imported_project_id"]}'
    p=client.get(base+'/issues-preview').json();assert client.post(base+'/issues',json={'fingerprint':p['approval_fingerprint']}).status_code==200
    issues={x['path']:x['issue_id'] for x in p['plan']['issues'] if x['code']=='TODO_COMMENT_REVIEW'};routes={}
    for f,i in issues.items():
        assert approve(base+'/issue-reviews/'+i,body()).status_code==200
        r=base+'/remediation-tasks/'+i;p=client.get(r+'/preview').json();assert client.post(r,json={'fingerprint':p['approval_fingerprint']}).status_code==200
        cs=[dict(id='S1',kind='python_syntax',path=f,requirement='Syntax'),dict(id='B1',kind='business_test',requirement='Business behavior')]
        if f=='main.py':cs.append(dict(id='S2',kind='baseline_unchanged',path='core.py',requirement='Protect core'))
        freeze(r+'/independent-acceptance',cs);routes[f]=r
    a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a))
    b=repair(routes['core.py'],'core.py','def f(): return 2\n')
    assert client.post(url+'/revisions/preview',json=request(issues['core.py'],v,b)).status_code==409
    assert client.get(url+'/revisions').json()['head']==v


def test_history_iteration_loss_blocks_review():
    from app.udf25.iteration import IterationChain
    _,_,url,orig,issues,routes=fixture();a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a))
    b=repair(routes['main.py'],'main.py','print(3)\n',parent=a);v2=merge(url,request(issues['main.py'],v,b))
    target=client.get(url+'/revisions').json()['imported_project_id']
    with SessionLocal() as db:
        row=db.query(IterationChain).filter_by(project_id=target,task=issues['main.py']).one();db.delete(row);db.commit()
    assert client.get(url+'/revisions/'+v2).status_code==409


def test_merge_rejects_added_deleted_and_conflicting_files():
    from app.udf25.workspace import sha
    def pack(items):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:
            for p,c in items.items():z.writestr(p,c)
        return b.getvalue()
    f={'main.py':'print(1)\n','README.md':'run','requirements.txt':''};orig=pack(f)
    for edited in [{**f,'extra.py':'pass'}, {k:v for k,v in f.items() if k!='README.md'}]:
        with pytest.raises(ValueError):rm.combine(orig,orig,orig,pack(edited))
    from fastapi import HTTPException
    with pytest.raises(HTTPException):rm.combine(orig,pack({**f,'main.py':'print(2)'}),orig,pack({**f,'main.py':'print(3)'}))


def test_historical_download_not_current_after_pause():
    _,_,url,orig,issues,routes=fixture();route=routes['main.py'];a=repair(route,'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a))
    assert toggle(route,'pause').status_code==200
    s=client.get(url+'/revisions').json();assert s['stale_source_issues']==[issues['main.py']] and not s['acceptance_allowed']
    assert client.get(url+'/revisions/'+v).status_code==200

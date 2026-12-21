import io
import zipfile
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from app.db import SessionLocal
from app.udf25 import integration_review as ir, local_repair_model as lm
from app.udf25.new_project_draft import NewProjectSnapshot
from app.project_import import read_baseline, ImportedBaseline
from app.models import Project
from test_udf25_r10e import setup, draft, save
from test_udf25_r11b import freeze, complete, preview, run, answer, plan
from test_udf25_r11 import enabled
from test_v20 import client


def target():
    slug='r11c-'+uuid4().hex[:12]
    return {'name':slug,'slug':slug}


def proposal(url):
    b=target(); r=client.post(url+'/integration/handoff/preview',json=b)
    assert r.status_code==200,r.text
    return {**b,'fingerprint':r.json()['fingerprint'],'confirmed':True}


def test_modular_static_report_before_after(monkeypatch,enabled):
    _,_,url=setup();freeze(url)
    assert client.get(url+'/integration/static').status_code==409
    complete(url,'core',monkeypatch)
    p=preview(url,'entry')
    async def invalid_contract(cfg,msg):
        return answer(p,[{'path':'main.py','content':'from core import absent\nimport os\nimport fake_dependency\n'}, {'path':'README.md','content':'Example'}, {'path':'requirements.txt','content':''}])
    monkeypatch.setattr(lm,'request_model',invalid_contract); assert run(url,p).json()['persisted']
    r=client.get(url+'/integration/static');assert r.status_code==200,r.text
    a=r.json(); assert not a['saved'] and not a['test_evidence']
    assert any(f['code']=='POSSIBLE_MISSING_EXPORT' and f['name']=='absent' for f in a['findings'])
    assert {f['name'] for f in a['external_imports_to_review']}=={'fake_dependency'}
    d=client.get(url+'/modules/assemble').json()['draft']; saved=save(url,d)
    b=client.get(url+'/integration/static').json();assert b['saved'] and b['revision']==a['revision']==saved['revision'] and b['fingerprint']!=a['fingerprint']


def test_graph_cycle_and_plan_edges():
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w') as z:
        z.writestr('core.py','import main\ndef total(x): return x\n')
        z.writestr('main.py','from core import total\n')
    p=plan();r=ir.static_report(f.getvalue(),p)
    assert {'STATIC_CYCLE_REVIEW','UNDECLARED_MODULE_EDGE'}<={x['code'] for x in r['findings']}
    assert not r['execution_allowed']


def test_handoff_roundtrip_existing_review(tmp_path):
    pid,i,url=setup();marker=tmp_path/'no-exec'
    d=draft(url,f'from pathlib import Path\nPath({str(marker)!r}).touch()\n# TODO review\n')
    assert client.post(url+'/integration/handoff/preview',json=target()).status_code==409
    saved=save(url,d); b=proposal(url)
    assert client.post(url+'/integration/handoff/confirm',json={**b,'confirmed':False}).status_code==409
    assert client.post(url+'/integration/handoff/confirm',json={**b,'slug':target()['slug']}).status_code==409
    r=client.post(url+'/integration/handoff/confirm',json=b); assert r.status_code==200,r.text
    h=r.json()['handoff'];new=h['imported_project_id']; assert new!=pid and h['source_revision']==saved['revision']
    assert client.get(url+'/integration/handoff').json()['handoff']==h
    original=client.get(url+'/download').content; baseline,snapshot=read_baseline(new)
    assert baseline['status']=='import_review' and ir.inventory(snapshot)==ir.inventory(original)
    base=f'/api/project-inspection/projects/{new}'; ledger=client.get(base+'/issues-preview').json()
    assert any(f['code']=='TODO_COMMENT_REVIEW' for f in ledger['plan']['issues'])
    assert client.post(base+'/issues',json={'fingerprint':ledger['approval_fingerprint']}).status_code==200
    assert client.get(base+'/architecture').status_code==200
    assert client.post(url+'/integration/handoff/confirm',json=b).status_code==409
    assert not marker.exists()


def test_concurrent_handoff():
    _,_,url=setup();save(url,draft(url));b=proposal(url)
    with ThreadPoolExecutor(2) as p: statuses=list(p.map(lambda _:client.post(url+'/integration/handoff/confirm',json=b).status_code,range(2)))
    assert sorted(statuses)==[200,409]


def test_tamper_and_missing_history():
    pid,i,url=setup();save(url,draft(url));r=client.post(url+'/integration/handoff/confirm',json=proposal(url)).json();new=r['handoff']['imported_project_id']
    with SessionLocal() as db:
        row=db.get(ImportedBaseline,new);row.snapshot=b'invalid';db.commit()
    assert client.get(url+'/integration/handoff').status_code==409
    with SessionLocal() as db:db.delete(db.get(ir.Handoff,(pid,i['id'])));db.commit()
    assert client.post(url+'/integration/handoff/preview',json=target()).status_code==409


def test_cross_project_and_changed_requirement():
    pid,i,url=setup();save(url,draft(url));b=proposal(url)
    _,_,other=setup();save(other,draft(other))
    assert client.post(other+'/integration/handoff/confirm',json=b).status_code==409
    tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1';x=client.get(tpl).json();assert client.post(tpl,json={'fingerprint':x['fingerprint']}).status_code==200
    assert client.post(url+'/integration/handoff/confirm',json=b).status_code==409
    assert client.get(url+'/integration/static').status_code==409


def test_filtered_files_fail_closed():
    _,_,url=setup();d=draft(url);d['paths'].append('schema.sql');d['files'].append({'path':'schema.sql','content':'CREATE TABLE demo (id INTEGER);'})
    d['context_fingerprint']=client.post(url+'/context',json={'paths':d['paths']}).json()['context_fingerprint'];save(url,d)
    r=client.post(url+'/integration/handoff/preview',json=target());assert r.status_code==409 and '排除' in r.text
    assert client.get(url+'/download').status_code==200


def test_signature_and_ledger_task_integration(monkeypatch,enabled,tmp_path):
    from test_import_issue_review import approve
    pid,i,url=setup();freeze(url);complete(url,'core',monkeypatch);p=preview(url,'entry')
    async def bad(cfg,msg):
        return answer(p,[{'path':'main.py','content':'from core import total, absent\ntotal()\n'}, {'path':'README.md','content':'Example'}, {'path':'requirements.txt','content':''}])
    monkeypatch.setattr(lm,'request_model',bad);assert run(url,p).json()['persisted']
    save(url,client.get(url+'/modules/assemble').json()['draft']); b=proposal(url)
    r=client.post(url+'/integration/handoff/confirm',json=b);assert r.status_code==200,r.text
    base=f'/api/project-inspection/projects/{r.json()["handoff"]["imported_project_id"]}'
    ledger=client.get(base+'/issues-preview').json();issues=ledger['plan']['issues']
    assert {'POSSIBLE_MISSING_EXPORT','POSSIBLE_CALL_SIGNATURE_MISMATCH'}<={f['code'] for f in issues}
    assert client.post(base+'/issues',json={'fingerprint':ledger['approval_fingerprint']}).status_code==200
    issue=next(x['issue_id'] for x in issues if x['code']=='POSSIBLE_CALL_SIGNATURE_MISMATCH')
    assert approve(base+'/issue-reviews/'+issue,{'decision':'confirmed','priority':'P1','rationale':'人工检查调用缺少必选参数','acceptance':'调用必须提供参数并通过独立测试'}).status_code==200
    route=base+'/remediation-tasks/'+issue
    pre=client.get(route+'/preview');assert pre.status_code==200,pre.text
    assert client.post(route,json={'fingerprint':pre.json()['approval_fingerprint']}).status_code==200
    assert client.get(base+'/remediation-tasks').json()['tasks'][0]['plan']['issue']['code']=='POSSIBLE_CALL_SIGNATURE_MISMATCH'
    from test_udf25_r08d import freeze as freeze_acceptance, evidence
    freeze_acceptance(route+'/independent-acceptance',[dict(id='S1',kind='python_syntax',path='main.py',requirement='Python syntax'),dict(id='B1',kind='business_test',requirement='Print the correct numeric result')])
    orig=client.get(url+'/download').content
    original_import=read_baseline(r.json()['handoff']['imported_project_id'])[1]
    repair=route+'/repair-draft'; ctx=client.post(repair+'/context',json={'paths':['main.py']});assert ctx.status_code==200,ctx.text
    c=ctx.json(); body=dict(paths=['main.py'],context_fingerprint=c['context_fingerprint'],diagnosis='人工修复预制测试样例',edits=[dict(path='main.py',before_sha256=c['context']['files'][0]['before_sha256'],content='from core import total\nprint(total(2))\n')])
    pre=client.post(repair+'/preview',json=body);assert pre.status_code==200,pre.text
    saved=client.post(repair+'/save',json={**body,'approval':pre.json()['approval'],'confirmed':True});assert saved.status_code==200,saved.text
    assert not saved.json()['model_called']
    blob=client.get(route+'/workspace/'+saved.json()['revision']);assert blob.status_code==200,blob.text
    # Only run exact fixture code authored in this test, never arbitrary model output.
    import subprocess,sys
    for tag,raw,expected_main in [('before',orig,b'from core import total, absent\ntotal()\n'),('after',blob.content,b'from core import total\nprint(total(2))\n')]:
        folder=tmp_path/tag;folder.mkdir()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            assert z.read('core.py')==b'def total(x):\n    return x+1\n' and z.read('main.py')==expected_main
            for n in ('main.py','core.py'): (folder/n).write_bytes(z.read(n))
        run_result=subprocess.run([sys.executable,'-E','-s','main.py'],cwd=folder,capture_output=True,text=True,timeout=20)
        if tag=='before': assert run_result.returncode!=0 and 'ImportError' in run_result.stderr
        else: assert run_result.returncode==0 and run_result.stdout.strip()=='3'
    assert not any(x['code'] in ('POSSIBLE_MISSING_EXPORT','POSSIBLE_CALL_SIGNATURE_MISMATCH') for x in ir.static_report(blob.content)['findings'])
    e=evidence(route+'/independent-acceptance')['report']; assert not e['acceptance_allowed'] and not e['independent_business_verified']
    assert client.get(url+'/download').content==orig and read_baseline(r.json()['handoff']['imported_project_id'])[1]==original_import


def test_atomic_handoff_rollback(monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    _,_,url=setup();save(url,draft(url));b=proposal(url)
    old=Session.commit
    def fail(self):
        if any(isinstance(x,ir.Handoff) for x in self.new): raise ir.IntegrityError('synthetic',{},Exception('rollback'))
        return old(self)
    monkeypatch.setattr(Session,'commit',fail)
    assert client.post(url+'/integration/handoff/confirm',json=b).status_code==409
    with SessionLocal() as db: assert db.scalar(select(Project.id).where(Project.slug==b['slug'])) is None
    monkeypatch.setattr(Session,'commit',old)
    assert client.post(url+'/integration/handoff/confirm',json=b).status_code==200

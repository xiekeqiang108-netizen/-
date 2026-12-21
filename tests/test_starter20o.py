import io,zipfile,subprocess,sys,json
from test_selection20n import setup_selection,draft,client
from app.db import SessionLocal
from app.models import TaskDependency
from sqlalchemy import delete


def prepare():
    base,url,body,data=setup_selection(dict(project_type='general',brief='Offline line deduplication',
        answers=dict(goal='Deduplicate nonempty lines',users='Local user',scope='Exact case sensitive lines in order',
                     data='UTF-8 stdin and stdout',security='No network or files',failure='Nonzero on invalid input',
                     deployment='Python 3.12',acceptance='Keep first occurrence and discard empty lines')))
    body.update(query='ordered line deduplication',candidates=[])
    body.update(module='Line tool',route='custom',repository='',commit='',license='',
                evidence='Use standard library only for local text processing',boundary='UTF-8 stdin to stdout',
                acceptance='Preserve first occurrence of each nonempty line')
    path,plan=draft(base,body)
    aid=path.split('/')[-1]
    assert client.post(path+'/decision',json=dict(approved=True,approver='owner',task_fingerprint=plan['fingerprint'])).status_code==200
    fp=client.get(path+'/task-plan').json()['fingerprint']
    root=base.replace('/api/','/api/v91/')+'/new-project-draft/'+str(body['interview'])
    starter=root+'/starter/'+aid
    assert client.get(starter+'/unique').status_code==409
    assert client.post(path+'/task-plan',json=dict(approved=True,fingerprint=fp)).status_code==200
    return root,starter,url,data


def run(folder):
    return subprocess.run([sys.executable,'-I','-S','-B','-c',
        "import sys,unittest;sys.path.insert(0,'.');unittest.main(module=None,argv=['test','discover','-s','tests'])"],
        cwd=folder,capture_output=True,timeout=10,env={'PYTHONUTF8':'1'})


def test_roundtrip(tmp_path):
    root,starter,_,_=prepare()
    response=client.get(starter+'/unique')
    assert response.status_code==200,response.text
    body=response.json()
    preview=client.post(root+'/preview',json=body)
    assert preview.status_code==200,preview.text
    approval=preview.json()['approval']
    save=dict(**body,approval=approval,confirmed=True)
    assert client.post(root+'/save',json=save).status_code==200
    assert client.post(root+'/save',json=save).status_code==409
    raw=client.get(root+'/download').content
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert set(z.namelist())=={'main.py','requirements.txt','plan.json','tests/test_main.py','README.md'}
        z.extractall(tmp_path)
    main=tmp_path/'main.py'
    baseline=main.read_bytes()
    assert run(tmp_path).returncode==0
    cli=subprocess.run([sys.executable,'-I','-S','main.py'],cwd=tmp_path,input='猫\n狗\n猫'.encode(),capture_output=True,timeout=10)
    assert cli.returncode==0 and cli.stdout=='猫\n狗\n'.encode()
    main.write_bytes(baseline.replace(b'if line)',b'if True)'))
    failed=run(tmp_path)
    assert failed.returncode==1 and b'FAIL: test_case_3' in failed.stderr
    main.write_bytes(main.read_bytes().replace(b'if True)',b'if line)'))
    assert run(tmp_path).returncode==0
    main.write_bytes(b'raise RuntimeError()')
    with zipfile.ZipFile(io.BytesIO(client.get(root+'/download').content)) as z:
        main.write_bytes(z.read('main.py'))
    assert main.read_bytes()==baseline and run(tmp_path).returncode==0


def test_binding():
    root,starter,url,data=prepare()
    body=client.get(starter+'/skeleton').json()
    assert client.post(root+'/preview',json=body).status_code==200
    body['files'][0]['content']+='tampered'
    assert client.post(root+'/preview',json=body).status_code==409
    assert client.get(starter+'/other').status_code==409
    assert client.post(url,json=data).status_code==200
    assert client.get(starter+'/skeleton').status_code==409


def test_dependencies():
    root,starter,_,_=prepare()
    body=client.get(starter+'/unique').json()
    preview=client.post(root+'/preview',json=body).json()
    plan=json.loads(next(f['content'] for f in body['files'] if f['path']=='plan.json'))
    with SessionLocal() as db:
        db.execute(delete(TaskDependency).where(TaskDependency.task_id.in_(list(plan['task_ids'].values()))))
        db.commit()
    assert client.post(root+'/save',json=dict(**body,approval=preview['approval'],confirmed=True)).status_code==409

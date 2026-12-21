"""Actual UDF API/SQLite + independently executed, trusted synthetic SKU fixture.
The intentionally defective fixture and manual replacement are not model output.
"""
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from uuid import uuid4
import hashlib

from local_http import TestClient
from openpyxl import load_workbook
from app.main import app
from app.project_import import read_baseline
from test_v20 import client
from test_project_import import upload, archive, BASE
from test_import_issue_review import approve
from test_udf25_r08d import freeze, evidence
from test_udf25_r08e import submit

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'sku_inventory'


def new_project():
    slug = 'sku-demo-' + uuid4().hex[:10]
    r = client.post('/api/projects', json={'name':slug,'slug':slug,'description':'synthetic offline SKU validation'})
    assert r.status_code == 200, r.text
    return r.json()['id']


def test_sku_requirement_template_and_approval():
    pid = new_project(); other = new_project()
    url = f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1'
    pre = client.get(url).json()
    assert pre['requires_review'] and pre['template']['project_type'] == 'general'
    assert TestClient(app).get(url).status_code == 401
    assert client.post(url.replace(f'/{pid}/',f'/{other}/'),json={'fingerprint':pre['fingerprint']}).status_code == 409
    r = client.post(url,json={'fingerprint':pre['fingerprint']}); assert r.status_code == 200,r.text
    draft = r.json(); assert draft['state']=='draft' and draft['missing']==[]
    flow = f'/api/v40/projects/{pid}/workflows'
    body = {'interview_id':draft['id'],'fingerprint':draft['fingerprint'],'title':'SKU validation'}
    assert client.post(flow,json=body).status_code==409
    assert client.post(f'/api/v33/projects/{pid}/interviews/{draft["id"]}/decision',json={'fingerprint':draft['fingerprint'],'approved':True}).status_code==200
    assert client.post(flow,json=body).status_code==200


def run_sample(folder, raw, data):
    # Only called with the shipped trusted code or a fixed single-line mutation of it.
    folder.mkdir()
    (folder/'inventory.py').write_bytes(raw)
    (folder/'sample.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    out = folder/'result.xlsx'
    cmd=[sys.executable,'-I',str(folder/'inventory.py'),str(folder/'sample.json'),str(out)]
    result=subprocess.run(cmd,cwd=folder,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    book=load_workbook(out,read_only=True)
    try:
        summary={row[2]:row[3] for row in list(book['颜色筛选'].values)[1:]}
        detail=list(book['库存明细'].values)
        formula=next(c for row in book['颜色筛选'].iter_rows() for c in row if c.value=='=1+1')
        assert formula.data_type=='s'
    finally: book.close()
    previous=out.read_bytes()
    again=subprocess.run(cmd,cwd=folder,capture_output=True,text=True,timeout=20)
    assert again.returncode!=0 and out.read_bytes()==previous
    return {'summary':summary,'detail_rows':len(detail)-1,'output_sha256':hashlib.sha256(previous).hexdigest(),'no_overwrite':True,'formula_literal':True}


def fixture_data():
    data=json.loads((EXAMPLE/'sample.json').read_text(encoding='utf-8'))
    p=data[0];p['colors']+=['Conflict','=1+1']
    p['observations'] += [dict(color='Conflict',size='S',state='in_stock'),dict(color='Conflict',size='S',state='out_of_stock'),dict(color='Conflict',size='S',state='in_stock'),dict(color='Conflict',size='M',state='in_stock'),dict(color='=1+1',size='S',state='in_stock'),dict(color='=1+1',size='M',state='in_stock')]
    return data


def test_actual_sku_import_repair_and_review_export(tmp_path):
    good=(EXAMPLE/'inventory.py').read_bytes()
    needle=b"eligible = all(v == 'in_stock' for v in states.values())"
    assert good.count(needle)==1
    bad=good.replace(needle,b"eligible = any(v == 'in_stock' for v in states.values())  # TODO: restore all-size criterion")
    data=fixture_data()
    before=run_sample(tmp_path/'before',bad,data)
    assert before['summary']['Coffee'] and before['summary']['Gray'] and before['summary']['Conflict']
    slug='sku-import-'+uuid4().hex[:10]
    raw=archive([('inventory.py',bad),('sample.json',json.dumps(data,ensure_ascii=False)),('requirements.txt','openpyxl>=3.1,<4\n'),('README.md','Offline synthetic SKU demonstration. No network.')])
    pre=upload('import-preview',raw,slug);assert pre.status_code==200,pre.text
    r=upload('register',raw,slug,pre.json()['approval_fingerprint']);assert r.status_code==200,r.text
    pid=r.json()['project_id']; base=BASE+f'projects/{pid}'
    assert client.get(f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1').status_code==409
    original=read_baseline(pid)[1]
    ledger=client.get(base+'/issues-preview').json()
    issue=next(x['issue_id'] for x in ledger['plan']['issues'] if x['code']=='TODO_COMMENT_REVIEW' and x['path']=='inventory.py')
    assert client.post(base+'/issues',json={'fingerprint':ledger['approval_fingerprint']}).status_code==200
    assert approve(base+'/issue-reviews/'+issue,{'decision':'confirmed','priority':'P1','rationale':'独立运行故障副本，部分缺货颜色被错误选中','acceptance':'只有全尺寸明确有货颜色入选'}).status_code==200
    path=base+'/remediation-tasks/'+issue
    p=client.get(path+'/preview').json();assert client.post(path,json={'fingerprint':p['approval_fingerprint']}).status_code==200
    a=path+'/independent-acceptance'; b=path+'/business-acceptance'
    freeze(a,[dict(id='S1',kind='python_syntax',path='inventory.py',requirement='Python syntax'),dict(id='B1',kind='business_test',requirement='all-size criterion and unknown rejection'),dict(id='B2',kind='business_test',requirement='literal Excel text and no overwrite')])
    submit(b,'spec',{'cases':[dict(id='B1',procedure='Run baseline and candidate on synthetic five-color input',expected='Only White and formula-like color eligible'),dict(id='B2',procedure='Read workbook cells and rerun with existing output',expected='Literal string and no overwrite')]})
    route=path+'/repair-draft'; ctx=client.post(route+'/context',json={'paths':['inventory.py']});assert ctx.status_code==200,ctx.text
    c=ctx.json(); f=c['context']['files'][0]
    body=dict(paths=['inventory.py'],context_fingerprint=c['context_fingerprint'],diagnosis='人工构造的已复现故障修复，不是模型生成',edits=[dict(path='inventory.py',before_sha256=f['before_sha256'],content=good.decode())])
    p=client.post(route+'/preview',json=body);assert p.status_code==200,p.text
    q=p.json();assert not q['model_called'] and 'any(' in q['changes']['inventory.py'] and 'all(' in q['changes']['inventory.py']
    r=client.post(route+'/save',json={**body,'approval':q['approval'],'confirmed':True});assert r.status_code==200,r.text
    downloaded=client.get(path+'/workspace/'+r.json()['revision']);assert downloaded.status_code==200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as z:
        assert z.read('inventory.py')==good
        with zipfile.ZipFile(io.BytesIO(original)) as old:
            assert set(z.namelist())==set(old.namelist())
            assert all(z.read(n)==old.read(n) for n in z.namelist() if n!='inventory.py')
        after=run_sample(tmp_path/'after',z.read('inventory.py'),data)
    assert after['summary']=={'White':True,'Coffee':False,'Gray':False,'Conflict':False,'=1+1':True}
    assert before['detail_rows']==after['detail_rows']==10
    assert read_baseline(pid)[1]==original
    evidence(a)
    # The actual external test data is hashed, but the API correctly treats it as a declaration.
    proof={'before':before,'after':after,'revision':r.json()['revision']}
    proof_bytes=json.dumps(proof,sort_keys=True).encode();(tmp_path/'external_report.json').write_bytes(proof_bytes)
    h=hashlib.sha256(proof_bytes).hexdigest()
    submit(b,'attest',{'environment':'synthetic Linux subprocess; manual test declaration','outcomes':[dict(id='B1',baseline='fail',candidate='pass',evidence_sha256=h),dict(id='B2',baseline='pass',candidate='pass',evidence_sha256=h)]})
    exp=client.get(b+'/export-preview');assert exp.status_code==200,exp.text
    export=client.post(b+'/export',json={'fingerprint':exp.json()['fingerprint'],'confirmed':True});assert export.status_code==200,export.text
    with zipfile.ZipFile(io.BytesIO(export.content)) as z:
        assert z.read('candidate.zip')==downloaded.content
        m=json.loads(z.read('manifest.json'));assert m['review_only'] and not m['production_ready'] and not m['delivery_allowed']
        for line in z.read('SHA256SUMS.txt').decode().splitlines():
            digest,name=line.split('  ',1);assert hashlib.sha256(z.read(name)).hexdigest()==digest
    assert not client.get(b).json()['independent_business_verified']
    (tmp_path/'review_package.zip').write_bytes(export.content)
    (tmp_path/'candidate.zip').write_bytes(downloaded.content)


def test_sku_invalid_input_rejected_without_output(tmp_path):
    data=fixture_data();data[0]['observations'][0]['state']='invalid'
    src=tmp_path/'sample.json';src.write_text(json.dumps(data),encoding='utf-8')
    out=tmp_path/'result.xlsx'
    r=subprocess.run([sys.executable,'-I',str(EXAMPLE/'inventory.py'),str(src),str(out)],cwd=tmp_path,capture_output=True,text=True,timeout=20)
    assert r.returncode!=0 and not out.exists()

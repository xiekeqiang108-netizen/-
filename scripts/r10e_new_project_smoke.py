"""Reproducible ordinary-project source ZIP smoke, trusted shipped sample only.
Runs no arbitrary user/model-generated code. Uses a fresh temporary UDF runtime.
"""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory(prefix='r10e-smoke-') as temp:
        base=Path(temp)
        os.environ['UDF_RUNTIME_ROOT']=str(base/'runtime')
        os.environ['UDF_ENABLE_SCHEDULER']='0'
        os.environ['UDF_OWNER_TOKEN']='r10e-test-only-0000000000000000000000'
        sys.path.insert(0,str(ROOT))
        from app.main import app
        from app.db import engine
        from fastapi.testclient import TestClient
        from openpyxl import load_workbook
        def check(r):
            r.raise_for_status(); return r.json()
        try:
            with TestClient(app,headers={'Authorization':'Basic '+base64.b64encode(('owner:'+os.environ['UDF_OWNER_TOKEN']).encode()).decode()}) as c:
                pid=check(c.post('/api/projects',json={'name':'R10E synthetic SKU','slug':'r10e-synthetic-sku','description':'Trusted sample smoke'}))['id']
                tpl=f'/api/v91/projects/{pid}/business-templates/sku-offline-inventory-v1'
                t=check(c.get(tpl)); i=check(c.post(tpl,json={'fingerprint':t['fingerprint']}))
                check(c.post(f'/api/v33/projects/{pid}/interviews/{i["id"]}/decision',json={'approved':True,'fingerprint':i['fingerprint']}))
                url=f'/api/v91/projects/{pid}/new-project-draft/{i["id"]}'
                trusted=ROOT/'examples'/'sku_inventory'
                files={'main.py':(trusted/'inventory.py').read_text(encoding='utf-8'),'sample.json':(trusted/'sample.json').read_text(encoding='utf-8'),'requirements.txt':(trusted/'requirements.txt').read_text(encoding='utf-8'),'README.md':'Trusted synthetic review example. After human review, run python main.py sample.json result.xlsx in an isolated test environment. Not production delivery.\n'}
                paths=list(files); ctx=check(c.post(url+'/context',json={'paths':paths}))
                draft={'paths':paths,'context_fingerprint':ctx['context_fingerprint'],'files':[{'path':p,'content':v} for p,v in files.items()]}
                p=check(c.post(url+'/preview',json=draft)); s=check(c.post(url+'/save',json={**draft,'approval':p['approval'],'confirmed':True}))
                response=c.get(url+'/download');response.raise_for_status();raw=response.content
                assert hashlib.sha256(raw).hexdigest()==s['revision'] and not s['production_ready']
                folder=base/'standalone';folder.mkdir()
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    assert set(z.namelist())==set(files)
                    for name,content in files.items():
                        assert z.read(name)==content.encode();(folder/name).write_bytes(z.read(name))
                # Exact byte-match to the shipped trusted code was verified above.
                run=subprocess.run([sys.executable,'-I',str(folder/'main.py'),'sample.json','result.xlsx'],cwd=folder,capture_output=True,text=True,timeout=20,check=True)
                book=load_workbook(folder/'result.xlsx',read_only=True)
                try: summary={r[2]:r[3] for r in list(book['颜色筛选'].values)[1:]}
                finally: book.close()
                assert summary=={'White':True,'Coffee':False,'Gray':False}
                print(json.dumps({'source':'manual_copy_of_trusted_shipped_example','model_called':False,'candidate_sha256':s['revision'],'files':s['files'],'standalone_exit_code':run.returncode,'business_fixture_summary':summary,'udf_required_at_runtime':False,'dependency_install_verified':False,'real_model_verified':False,'production_ready':False},ensure_ascii=False,indent=2))
        finally: engine.dispose()

if __name__=='__main__': main()

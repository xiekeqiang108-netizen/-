"""Real API/DB, trusted host comparison, Docker substitute."""
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from local_http import TestClient
from app.main import app
from app.db import SessionLocal
from app.docker_runner import run_bounded
from app.udf25 import business_oracle as bo, cumulative_test as ct
from test_udf25_r11e import project, enabled, isolated_test_history, FakeDocker, IMAGE, decision
from test_udf25_r11d import fixture, repair, merge, request
from test_v20 import client

CASE={'id':'business1','requirement':'Print the expected number','args':[],'expected_output':'2\n'}

def frozen(url,cases=None):
    body={'cases':cases or [CASE]};r=client.post(url+'/business-oracle/preview',json=body);assert r.status_code==200,r.text
    r=client.post(url+'/business-oracle/freeze',json={**body,'fingerprint':r.json()['fingerprint'],'confirmed':True});assert r.status_code==200,r.text
    return r.json()

def grant(url,rev,case='business1',image=IMAGE):
    r=client.post(url+'/cumulative-tests/preview',json={'revision':rev,'image_id':image,'oracle_case':case});assert r.status_code==200,r.text
    r=decision(url,r.json());assert r.status_code==200,r.text
    return r.json()

def result(value,code=0):
    raw=value.encode();r=subprocess.CompletedProcess([],code,value[-12000:],'');r.full_output={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return r

def fake(monkeypatch,value,code=0):
    def create(self,start,directory):
        assert start['policy']['argv'][:5]==['python','-B','-E','-s','/workspace/main.py']
        assert 'oracle' not in start and 'expected_output' not in str(start)
        assert not (directory/'business_oracle.json').exists()
        return 'b'*64
    monkeypatch.setattr(FakeDocker,'create',create);monkeypatch.setattr(FakeDocker,'execute',lambda *a:result(value,code))

def test_exact_pass_and_failure_despite_zero_exit(enabled,monkeypatch):
    pid,i,url,v,_,_=project();f=frozen(url);fake(monkeypatch,'2\n');g=grant(url,v)
    assert g['plan']['oracle']['spec']==f['fingerprint'] and 'expected_output' not in str(g['plan'])
    r=ct.run(pid,i,g['id'],g['fingerprint']);assert r['oracle_result']['outcome']=='pass' and not r['acceptance_allowed']
    fake(monkeypatch,'wrong\n');g=grant(url,v);r=ct.run(pid,i,g['id'],g['fingerprint'])
    assert r['state']=='exit_zero_unverified' and r['oracle_result']['outcome']=='fail'
    assert client.get(url+'/business-oracle').json()['comparisons'][0]['current']=='fail'
    with pytest.raises(HTTPException):ct.run(pid,i,g['id'],g['fingerprint'])

def test_freeze_once_auth_cross_project_and_tampering(enabled):
    pid,i,url,v,_,_=project();q=client.post(url+'/business-oracle/preview',json={'cases':[CASE]});assert q.status_code==200
    b={'cases':[CASE],'fingerprint':q.json()['fingerprint'],'confirmed':True}
    _,_,url2,v2,_,_=project();assert client.post(url2+'/business-oracle/freeze',json=b).status_code==409
    assert TestClient(app).get(url+'/business-oracle').status_code==401
    assert client.post(url+'/business-oracle/freeze',json={**b,'cases':[dict(CASE,expected_output='wrong')]}).status_code==409
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(lambda _:client.post(url+'/business-oracle/freeze',json=b).status_code,range(2)))==[200,409]
    g=grant(url,v)
    with SessionLocal() as db:
        row=db.get(bo.Contract,(pid,i));row.payload='{}';db.commit()
    assert client.get(url+'/business-oracle').status_code==409
    with pytest.raises(HTTPException):ct.run(pid,i,g['id'],g['fingerprint'])
    with SessionLocal() as db:
        row=db.get(bo.Contract,(pid,i));db.delete(row);db.commit()
    assert client.get(url+'/business-oracle').status_code==409

def test_baseline_improvement_regression(enabled,monkeypatch):
    pid,i,url,orig,issues,routes=fixture();iid=i['id'];frozen(url);fake(monkeypatch,'1\n');g=grant(url,orig)
    assert ct.run(pid,iid,g['id'],g['fingerprint'])['oracle_result']['outcome']=='fail'
    a=repair(routes['main.py'],'main.py','print(2)\n');v=merge(url,request(issues['main.py'],orig,a));fake(monkeypatch,'2\n');g=grant(url,v)
    assert ct.run(pid,iid,g['id'],g['fingerprint'])['oracle_result']['outcome']=='pass'
    s=client.get(url+'/business-oracle').json()['comparisons'][0];assert (s['change'],s['previous_revision'],s['current_revision'])==('improved',orig,v)
    b=repair(routes['main.py'],'main.py','print(4)\n',parent=a);v2=merge(url,request(issues['main.py'],v,b));fake(monkeypatch,'4\n');g=grant(url,v2)
    ct.run(pid,iid,g['id'],g['fingerprint']);assert client.get(url+'/business-oracle').json()['comparisons'][0]['change']=='regressed'

def test_full_output_not_tail_and_missing_digest(enabled,monkeypatch,tmp_path):
    p=run_bounded([sys.executable,'-c',"import sys;sys.stdout.buffer.write(b'x'*15000+b'2\\n')"],cwd=tmp_path,timeout=5)
    assert len(p.stdout)==12000 and p.full_output=={'sha256':hashlib.sha256(b'x'*15000+b'2\n').hexdigest(),'bytes':15002}
    pid,i,url,v,_,_=project();frozen(url);fake(monkeypatch,'x'*15000+'2\n');g=grant(url,v)
    assert ct.run(pid,i,g['id'],g['fingerprint'])['oracle_result']['outcome']=='fail'
    monkeypatch.setattr(FakeDocker,'execute',lambda *a:subprocess.CompletedProcess([],0,'2\n',''));g=grant(url,v)
    r=ct.run(pid,i,g['id'],g['fingerprint']);assert r['oracle_result']['outcome']=='inconclusive' and r['state']=='infrastructure_error'

def test_nonzero_not_repair_evidence_and_cleanup_uncertain(enabled,monkeypatch):
    pid,i,url,v,_,_=project();frozen(url);fake(monkeypatch,'2\n',1);g=grant(url,v)
    assert ct.run(pid,i,g['id'],g['fingerprint'])['oracle_result']['outcome']=='fail'
    assert client.get(url+'/cumulative-tests/'+g['id']+'/repair-options').status_code==409
    monkeypatch.setattr(FakeDocker,'cleanup',lambda *a:False);g=grant(url,v)
    r=ct.run(pid,i,g['id'],g['fingerprint']);assert r['oracle_result']['outcome']=='inconclusive' and r['state']=='cleanup_unconfirmed'
    assert client.post(url+'/cumulative-tests/preview',json={'revision':v,'image_id':IMAGE}).status_code==409

def test_stale_stop_and_fixed_arguments(enabled,monkeypatch):
    pid,i,url,v,routes,_=project();frozen(url,[dict(CASE,args=['--fake','; echo not-shell'])]);fake(monkeypatch,'2\n');g=grant(url,v)
    assert g['plan']['policy']['argv']==['python','-B','-E','-s','/workspace/main.py','--fake','; echo not-shell']
    start,_=ct.reserve(pid,i,g['id'],g['fingerprint']);monkeypatch.setenv('UDF_ENABLE_R11E_LOCAL_STOP','1')
    from app.udf25 import run_stop
    monkeypatch.setattr(run_stop,'signal_container',lambda *a:'signal_unconfirmed')
    p=ct.stop(pid,i,g['id']);ct.stop(pid,i,g['id'],p['approval'])
    r=ct.finish(start,dict(state='exit_zero_unverified',exit_code=0,cleanup_confirmed=True,full_output=result('2\n').full_output))
    assert r['state']=='stale' and r['oracle_result']['outcome']=='inconclusive'

def test_validation_and_no_contract():
    _,_,url,v,_,_=project();assert client.post(url+'/cumulative-tests/preview',json={'revision':v,'image_id':IMAGE,'oracle_case':'business1'}).status_code==409
    for cases in ([CASE,CASE],[dict(CASE,args=['\n'])],[dict(CASE,expected_output='汉'*2000)],[dict(CASE,command='python')]):
        assert client.post(url+'/business-oracle/preview',json={'cases':cases}).status_code==422


def test_trusted_fixed_fixture_real_output_and_case_coverage(enabled,monkeypatch):
    pid,i,url,v,_,_=project();frozen(url,[CASE,dict(CASE,id='unrun',args=['other'])]);fake(monkeypatch,'2\n')
    # Real subprocess only for a known fixture after byte-for-byte verification.
    # This substitutes transport, not actual container isolation. Never use on arbitrary code.
    def actual(self,ident,timeout):
        p=self.directory/'candidate'/'main.py'
        assert p.read_bytes()==b'print(2)\n'
        return run_bounded([sys.executable,'-I','-S','-B','-c',
            "import sys;sys.stdout.reconfigure(newline='\\n');exec(compile(open(sys.argv[1],'rb').read(),sys.argv[1],'exec'))",str(p)],
            cwd=self.directory,timeout=5)
    monkeypatch.setattr(FakeDocker,'execute',actual)
    g=grant(url,v);r=ct.run(pid,i,g['id'],g['fingerprint']);assert r['oracle_result']['outcome']=='pass'
    s=client.get(url+'/business-oracle').json();assert s['case_count']==2 and not s['requirement_coverage_verified']
    assert s['per_image'][0]['counts']=={'pass':1,'fail':0,'inconclusive':0,'not_run':1}
    assert s['per_image'][0]['case_outcomes']['unrun']=='not_run'

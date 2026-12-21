import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import pytest

BASE = Path(__file__).resolve().parents[1]/'examples'/'erp_orders'
spec = importlib.util.spec_from_file_location('erp_orders',BASE/'orders.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def row(store, oid='001', currency='USD', gross=1000):
    return dict(store=store,id=oid,currency=currency,gross=gross,refund=100,fee=150)

def test_fifty_store_isolation_and_idempotency(tmp_path):
    db=tmp_path/'ledger.db'; m.initialize(db)
    def work(i):
        store=f'S{i}'; m.register(db,store,'US'); r=row(store,gross=1000+i)
        assert m.ingest(db,store,[r]) == {'inserted':1,'repeated':0}
        assert m.ingest(db,store,[r]) == {'inserted':0,'repeated':1}
        return m.summary(db,store)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(work,range(52)))
    assert [r['net'] for r in results] == list(range(750,802))
    assert all(r['count']==1 for r in results)
    with pytest.raises(ValueError): m.ingest(db,'S0',[row('S1')])
    with pytest.raises(ValueError): m.ingest(db,'S0',[row('S0','002'),row('S0',gross=2000)])
    assert m.summary(db,'S0')['count']==1
    with pytest.raises(ValueError): m.ingest(db,'S0',[row('S0','002',gross=True)])
    with pytest.raises(ValueError): m.ingest(db,'S0',[row('S0','002',currency='JPY')])
    assert m.summary(db,'S0')['count']==1
    copy=tmp_path/'snapshot.db'; m.snapshot(db,copy)
    assert m.summary(copy,'S51')==m.summary(db,'S51')
    with pytest.raises(FileExistsError): m.snapshot(db,copy)
    m.ingest(db,'S51',[row('S51','002')])
    assert m.summary(copy,'S51')['count']==1

def test_independent_cli_currency_and_no_overwrite(tmp_path):
    db=tmp_path/'ledger.db'
    cmd=[sys.executable,'-I',str(BASE/'orders.py'),str(BASE/'sample.json'),str(db)]
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    rows=json.loads(result.stdout)
    assert [(r['currency'],r['minor_digits'],r['net']) for r in rows]==[('USD',2,750),('JPY',0,1800)]
    before=db.read_bytes()
    assert subprocess.run(cmd,capture_output=True,timeout=15).returncode!=0
    assert db.read_bytes()==before

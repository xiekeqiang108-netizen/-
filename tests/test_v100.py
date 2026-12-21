"""Release candidate smoke tests, with only trusted synthetic data."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
from scripts import acceptance_probe

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('name,entry,output', [('listing_ai','listing.py',None), ('sku_inventory','inventory.py','result.xlsx'), ('erp_orders','orders.py','result.db')])
def test_independent_shipped_sample(tmp_path,name,entry,output):
    src = ROOT/'examples'/name
    for file in (entry,'sample.json'):
        (tmp_path/file).write_bytes((src/file).read_bytes())
    cmd = [sys.executable,'-I',str(tmp_path/entry),str(tmp_path/'sample.json')]
    if output: cmd.append(str(tmp_path/output))
    result = subprocess.run(cmd,cwd=tmp_path,capture_output=True,text=True,timeout=15)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    if name == 'listing_ai':
        assert payload['validation']['valid'] and not payload['validation']['publish_allowed']
    elif name == 'sku_inventory':
        from openpyxl import load_workbook
        book = load_workbook(tmp_path/output,read_only=True)
        try: assert len(book.sheetnames)==2 and payload['eligible']>0
        finally: book.close()
    else:
        assert payload and acceptance_probe.database(tmp_path/output)=='ok'


def test_acceptance_lists_business_dependency(tmp_path,monkeypatch):
    monkeypatch.setattr(acceptance_probe,'command',lambda *a,**k:False)
    result=acceptance_probe.inspect(tmp_path)
    assert 'openpyxl' in result['checks']['dependencies']
    assert result['production_ready'] is False
    assert result['checks']['database']=='missing'

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import pytest
from openpyxl import load_workbook

BASE = Path(__file__).resolve().parents[1] / 'examples' / 'sku_inventory'
spec = importlib.util.spec_from_file_location('inventory', BASE / 'inventory.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def sample():
    return json.loads((BASE / 'sample.json').read_text())


def test_matrix_missing_conflict_and_batch():
    data = sample()
    rows = m.analyze(data)
    assert [r['eligible'] for r in rows] == [True, False, False]
    assert rows[2]['sizes']['M'] == 'unknown'
    data[0]['observations'].extend([{'color':'White','size':'S','state':'out_of_stock'}, {'color':'White','size':'S','state':'in_stock'}])
    assert m.analyze(data)[0]['sizes']['S'] == 'unknown'
    with pytest.raises(ValueError): m.analyze(data + data)
    with pytest.raises(ValueError): m.analyze([])
    data[0]['sizes'] = []
    with pytest.raises(ValueError): m.analyze(data)


def test_independent_excel_and_formula_safety(tmp_path):
    data = sample()
    data[0]['product_id'] = '=1+1'
    source = tmp_path / 'input.json'
    source.write_text(json.dumps(data))
    output = tmp_path / 'output.xlsx'
    cmd = [sys.executable, '-I', str(BASE/'inventory.py'), str(source), str(output)]
    completed = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {'colors':3,'eligible':1}
    wb = load_workbook(output)
    assert wb['颜色筛选']['B2'].value == '=1+1'
    assert wb['颜色筛选']['B2'].data_type == 's'
    assert wb['颜色筛选']['D2'].value is True
    assert wb['库存明细'].max_row == 7
    wb.close()
    before = output.read_bytes()
    assert subprocess.run(cmd,capture_output=True,timeout=15).returncode != 0
    assert output.read_bytes() == before

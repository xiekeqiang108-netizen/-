"""Synthetic trusted business releases, independently deployed and restarted."""
import hashlib
import subprocess
import sys
import venv
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.bootstrap import initialize
from app.delivery import git
from app.release import export
from app.deploy import prepare

CASES = {
    'listing': '''def valid(s): return bool(s.strip()) and len(s)<=68
assert valid('a'*68) and not valid('a'*69) and not valid(' ')
print('listing-ok')
''',
    'erp': '''import sqlite3
with sqlite3.connect('orders.db') as db:
    db.execute('CREATE TABLE IF NOT EXISTS orders(store TEXT, id TEXT, cents INTEGER, PRIMARY KEY(store,id))')
    db.executemany('INSERT OR IGNORE INTO orders VALUES(?,?,?)',[('A','1',100),('B','1',900),('A','2',200)])
    assert db.execute('SELECT SUM(cents) FROM orders WHERE store=?',('A',)).fetchone()[0]==300
    assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==3
    assert db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
print('erp-ok')
''',
    'sku': '''def available(colors): return [c for c,s in colors.items() if s and all(v is True for v in s.values())]
assert available({'red':{'S':True,'M':False},'blue':{'S':True,'M':True},'unknown':{'S':None},'empty':{}})==['blue']
print('sku-ok')
''',
}

def test_parallel_independent_business_releases(tmp_path):
    def worker(item):
        name,source=item
        root=tmp_path/name; root.mkdir(); initialize(root)
        (root/'app.py').write_text(source,encoding='utf-8')
        git(root,'add','app.py'); git(root,'commit','-m','trusted business fixture')
        package=tmp_path/(name+'.zip'); export(root,package,['app.py'])
        dest=tmp_path/(name+'-installed')
        prepare(package,dest,'app.py',hashlib.sha256(package.read_bytes()).hexdigest())
        venv.EnvBuilder(with_pip=False).create(dest/'.venv')
        exe=dest/'.venv'/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
        for _ in range(10):
            assert subprocess.check_output([str(exe),'-I','app.py'],cwd=dest,timeout=10).strip()==(name+'-ok').encode()
        assert not (root/'orders.db').exists()
        return dest
    with ThreadPoolExecutor(max_workers=3) as pool:
        dirs=list(pool.map(worker,CASES.items()))
    assert sum((p/'orders.db').exists() for p in dirs)==1

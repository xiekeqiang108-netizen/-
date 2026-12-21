import io, tempfile, unittest, zipfile, sqlite3
from pathlib import Path
from app.udf25.workspace import Workspace, inventory, sha

def archive(items):
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w') as z:
        for k,v in items:
            zi=zipfile.ZipInfo('entry'); zi.filename=k  # 保留原始名称，避免 Windows zipfile 自动转换反斜杠
            z.writestr(zi,v)
    return f.getvalue()
class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.old=archive([('app.py','x=1')]); self.new=archive([('app.py','x=2')]); self.db=Path(self.tmp.name)/'candidate.db'
        self.r=dict(project='p',task='t',current=True,execution_allowed=False,closed=False,baseline=sha(self.old),review='a'*64,spec='b'*64)
        self.w=Workspace(self.db,lambda p,t:self.r,lambda a,p,op:a=='owner' and p=='p')
    def preview(self): return self.w.preview('p','t','owner',self.old,self.new)
    def save(self): return self.w.save('p','t','owner',self.old,self.new,self.preview()['approval'])
    def test_roundtrip(self):
        r=self.save(); self.assertEqual(r['diff'],{'app.py':'changed'}); self.assertFalse(r['execution_allowed']); self.assertEqual(self.w.read('p','t','owner',r['revision']),self.new)
    def test_permission(self):
        with self.assertRaises(PermissionError): self.w.preview('p','t','guest',self.old,self.new)
    def test_stale(self):
        r=self.preview(); self.r['review']='c'*64
        with self.assertRaises(ValueError): self.w.save('p','t','owner',self.old,self.new,r['approval'])
    def test_old_snapshot(self):
        r=self.save(); self.r['current']=False
        with self.assertRaises(ValueError): self.w.read('p','t','owner',r['revision'])
    def test_baseline(self):
        with self.assertRaises(ValueError): self.w.preview('p','t','owner',self.new,self.old)
    def test_noop(self):
        with self.assertRaises(ValueError): self.w.preview('p','t','owner',self.old,self.old)
    def test_paths(self):
        for name in ('../a.py','C:/a.py','CON.py','.env','a\\b.py','a.py/../b.py'):
            with self.subTest(name=name), self.assertRaises(ValueError): inventory(archive([(name,'x')]))
    def test_duplicate(self):
        with self.assertRaises(ValueError): inventory(archive([('a.py','x'),('A.py','y')]))
    def test_tamper(self):
        r=self.save()
        c=sqlite3.connect(self.db)
        try:
            with c: c.execute('UPDATE candidate_workspace SET snapshot=?',(self.old,))
        finally:
            c.close()
        with self.assertRaises(ValueError): self.w.read('p','t','owner',r['revision'])
    def test_cross_task(self):
        with self.assertRaises(ValueError): self.w.preview('p','other','owner',self.old,self.new)
    def test_repeat(self):
        self.save()
        with self.assertRaises(sqlite3.IntegrityError): self.save()

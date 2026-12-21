import tempfile, unittest, zipfile, sqlite3
from pathlib import Path
from app.udf25.preflight import inspect_zip,inspect_db
class Preflight(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root=Path(self.temp.name)
    def archive(self,entries):
        p=self.root/'sample.zip'
        with zipfile.ZipFile(p,'w') as z:
            for name,content in entries: z.writestr(name,content)
        return p
    def test_routes_and_models_without_execution(self):
        p=self.archive([('app/main.py','raise RuntimeError("never run")\n@app.post("/tasks")\ndef task(): pass\nclass Task:\n __tablename__="tasks"\n')]); r=inspect_zip(p)
        self.assertEqual(r['route_candidates'][0]['path'],'/tasks'); self.assertEqual(r['model_candidates'][0]['table'],'tasks'); self.assertFalse(r['integration_approved'])
    def test_traversal(self):
        with self.assertRaises(ValueError): inspect_zip(self.archive([('../x.py','pass')]))
    def test_duplicate(self):
        with self.assertRaises(ValueError): inspect_zip(self.archive([('a.py','pass'),('A.py','pass')]))
    def test_parse_error(self): self.assertEqual(inspect_zip(self.archive([('a.py','def x(')]))['inspection_gaps'][0]['reason'],'parse_error')
    def test_read_only_db(self):
        p=self.root/'copy.db'; c=sqlite3.connect(p); c.execute('CREATE TABLE task(id INTEGER PRIMARY KEY, secret TEXT)'); c.execute("INSERT INTO task VALUES(1,'private-value')"); c.commit(); c.close(); old=p.read_bytes(); r=inspect_db(p); self.assertEqual(p.read_bytes(),old); self.assertNotIn('private-value',str(r)); self.assertEqual(r['tables']['task'][0]['name'],'id')
    def test_wal_rejection(self):
        p=self.root/'copy.db'; p.touch(); Path(str(p)+'-wal').touch()
        with self.assertRaises(ValueError): inspect_db(p)

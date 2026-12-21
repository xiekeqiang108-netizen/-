import unittest,tempfile, pathlib
from app.udf25.store import Store
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.s=Store(pathlib.Path(self.tmp.name)/'test.db'); self.r='a'*64
        self.s.create('p','t',self.r,['case'],'owner')
    def approve(self,t='t'): self.s.approve('p',t,self.r,'owner')
    def evidence(self,t='t'): self.s.record('p',t,self.r,'case','pass',b'report','runner')
    def finish(self,t='t'):
        self.approve(t); self.evidence(t); self.s.accept('p',t,self.r,'owner'); self.s.close('p',t,self.r,'owner')
    def test_normal(self):
        self.finish(); self.assertEqual(self.s.status('p','t')['closed'],1)
    def test_unapproved(self):
        with self.assertRaises(ValueError): self.evidence()
    def test_no_evidence(self):
        self.approve()
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')
    def test_no_accept(self):
        self.approve(); self.evidence()
        with self.assertRaises(ValueError): self.s.close('p','t',self.r,'owner')
    def test_revoke(self):
        self.finish(); self.s.revoke('p','t','owner'); self.assertFalse(self.s.status('p','t')['closed'])
        with self.assertRaises(ValueError): self.s.close('p','t',self.r,'owner')
    def test_revision(self):
        self.finish(); self.s.revise('p','t','b'*64,'owner'); self.assertFalse(self.s.status('p','t')['closed'])
        with self.assertRaises(ValueError): self.approve()
    def test_reopen(self):
        self.finish(); self.s.reopen('p','t','owner')
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')
    def test_tamper(self):
        self.approve(); self.evidence()
        with self.s.tx() as c: c.execute("UPDATE evidence SET artifact=?",(b'bad',))
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')
    def test_cycle(self):
        self.s.create('p','d',self.r,['case'],'owner'); self.s.add_dependency('p','t','d','owner')
        with self.assertRaises(ValueError): self.s.add_dependency('p','d','t','owner')
    def test_dependency_reopen(self):
        self.s.create('p','d',self.r,['case'],'owner'); self.s.add_dependency('p','t','d','owner'); self.finish('d'); self.finish(); self.s.revoke('p','d','owner'); self.assertFalse(self.s.status('p','t')['closed'])
    def test_cross_project(self):
        self.s.create('q','d',self.r,['case'],'owner')
        with self.assertRaises(ValueError): self.s.add_dependency('p','t','d','owner')
    def test_rollback(self):
        with self.assertRaises(ValueError): self.s.approve('p','t',self.r,'')
        self.assertIsNone(self.s.status('p','t')['approved'])
    def test_evidence_replacement(self):
        self.finish(); self.s.record('p','t',self.r,'case','fail',b'failure','runner'); self.assertFalse(self.s.status('p','t')['closed'])
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')

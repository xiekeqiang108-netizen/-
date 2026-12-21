import unittest,tempfile,sqlite3
from pathlib import Path
from contextlib import closing
from app.udf25.storage import StorageGuard,checkpoint,migrate_candidate
from app.udf25.secured import SecuredCommands,retry_locked,verified_backup

class SecuredTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.p=Path(t.name)/'db'; self.s=StorageGuard(self.p,min_free=0); self.k=b'a'*32
        self.s.create('p','t','a'*64,['case'],'owner'); self.g=SecuredCommands(self.s,self.k)
        self.m=checkpoint(self.p,self.k); self.h=self.s.verify_history('p')['head']
    def run_cmd(self,m): return self.g.execute(m,'p','one',self.h,'approve',t='t',revision='a'*64,actor='owner')
    def test_success_and_replay(self):
        r,m=self.run_cmd(self.m); self.assertFalse(r['replayed']); self.assertEqual(m,checkpoint(self.p,self.k)); self.assertTrue(self.run_cmd(m)[0]['replayed'])
    def test_stale_checkpoint(self):
        self.run_cmd(self.m)
        with self.assertRaises(ValueError): self.run_cmd(self.m)
    def test_tampered_receipt(self):
        _,m=self.run_cmd(self.m)
        with closing(sqlite3.connect(self.p)) as c: c.execute("UPDATE command_receipt SET head='bad'"); c.commit()
        with self.assertRaises(ValueError): self.run_cmd(m)
    def test_migration_rollback(self):
        def fail(): raise RuntimeError('injected')
        with self.assertRaises(RuntimeError): migrate_candidate(self.p,_before_commit=fail)
        self.assertEqual(checkpoint(self.p,self.k),self.m)
        with closing(sqlite3.connect(self.p)) as c: self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='idx_history_project_seq'").fetchone())
    def test_backup(self):
        d=self.p.with_name('backup'); self.assertEqual(verified_backup(self.s,d,self.k,self.m),d)
    def test_backup_mismatch(self):
        self.run_cmd(self.m)
        with self.assertRaises(ValueError): verified_backup(self.s,self.p.with_name('backup'),self.k,self.m)
    def test_retry(self):
        calls=[]
        def op():
            calls.append(1)
            if len(calls)<3:
                e=sqlite3.OperationalError('locked'); e.sqlite_errorcode=sqlite3.SQLITE_BUSY; raise e
            return 42
        self.assertEqual(retry_locked(op,delay=0),42); self.assertEqual(len(calls),3)
    def test_no_retry_other_error(self):
        calls=[]
        def op(): calls.append(1); raise sqlite3.OperationalError('other')
        with self.assertRaises(sqlite3.OperationalError): retry_locked(op,delay=0)
        self.assertEqual(len(calls),1)

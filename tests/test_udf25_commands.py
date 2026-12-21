import unittest,tempfile,pathlib,sqlite3,concurrent.futures,threading
from app.udf25.commands import GuardedStore,validate_backup
from app.udf25.store import Store

class CommandTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.path=pathlib.Path(d.name)/'test.db'; self.s=GuardedStore(self.path); self.r='a'*64
        self.s.create('p','t',self.r,['case'],'owner'); self.head=self.s.verify_history('p')['head']
    def approve(self,key='one',head=None): return self.s.execute('p',key,head or self.head,'approve',t='t',revision=self.r,actor='owner')
    def test_retry(self):
        a=self.approve(); b=self.approve(); self.assertTrue(b['replayed']); self.assertEqual(a['head'],b['head']); self.assertEqual(len(self.s.history_report('p')['events']),2)
    def test_conflicting_request(self):
        self.approve(); self.assertRaises(ValueError,self.s.execute,'p','one',self.head,'reopen',t='t',actor='owner')
    def test_stale(self):
        self.approve(); self.assertRaises(ValueError,self.approve,'two')
    def test_parallel_conflict(self):
        barrier=threading.Barrier(2)
        def go(key):
            barrier.wait()
            try: self.approve(key); return True
            except ValueError: return False
        with concurrent.futures.ThreadPoolExecutor(2) as e: self.assertEqual(sorted(e.map(go,['one','two'])),[False,True])
    def test_parallel_retry(self):
        with concurrent.futures.ThreadPoolExecutor(4) as e: results=list(e.map(lambda _:self.approve(),range(4)))
        self.assertEqual(sum(not r['replayed'] for r in results),1)
    def test_rollback_receipt(self):
        with self.assertRaises(ValueError): self.s.execute('p','one',self.head,'approve',t='t',revision=self.r,actor='')
        self.assertFalse(self.approve()['replayed'])
    def test_integrity_block_direct(self):
        with self.s.tx() as c: c.execute('UPDATE task SET closed=1')
        with self.assertRaises(ValueError): self.s.approve('p','t',self.r,'owner')
    def test_integrity_block_retry(self):
        self.approve()
        with self.s.tx() as c: c.execute('UPDATE task SET closed=1')
        with self.assertRaises(ValueError): self.approve()
    def test_backup(self):
        a=self.approve(); dest=self.path.with_name('backup.db'); self.s.backup(dest); self.assertEqual(validate_backup(dest),{'p':a['head']}); restored=GuardedStore(dest); self.assertTrue(restored.execute('p','one',self.head,'approve',t='t',revision=self.r,actor='owner')['replayed'])
    def test_backup_no_overwrite(self):
        dest=self.path.with_name('backup.db'); dest.write_bytes(b'keep'); self.assertRaises(FileExistsError,self.s.backup,dest); self.assertEqual(dest.read_bytes(),b'keep')
    def test_bad_backup(self):
        with self.s.tx() as c: c.execute('UPDATE task SET closed=1')
        dest=self.path.with_name('backup.db'); self.assertRaises(ValueError,self.s.backup,dest); self.assertFalse(dest.exists())
    def test_expected_head(self):
        dest=self.path.with_name('backup.db'); self.s.backup(dest); self.approve(); self.assertRaises(ValueError,validate_backup,dest,{'p':self.s.verify_history('p')['head']})
    def test_missing_history_not_rebased(self):
        with self.s.tx() as c:
            c.execute('DROP TRIGGER guard_history_event_DELETE'); c.execute('DELETE FROM history_event')
        reopened=Store(self.path); self.assertFalse(reopened.verify_history('p')['ok']); self.assertRaises(ValueError,reopened.approve,'p','t',self.r,'owner')
    def test_independent_projects(self):
        self.s.create('q','t',self.r,['case'],'owner'); h=self.s.verify_history('q')['head']
        with concurrent.futures.ThreadPoolExecutor(2) as e:
            a=e.submit(self.approve); b=e.submit(self.s.execute,'q','one',h,'approve',t='t',revision=self.r,actor='owner'); self.assertFalse(a.result()['replayed']); self.assertFalse(b.result()['replayed'])

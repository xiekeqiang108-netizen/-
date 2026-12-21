import unittest, tempfile, pathlib, sqlite3
from app.udf25.store import Store

class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=pathlib.Path(tmp.name)/'history.db'; self.s=Store(self.path); self.r='a'*64
        self.s.create('p','t',self.r,['case'],'owner'); self.s.approve('p','t',self.r,'owner')
    def record(self,outcome='pass',artifact=b'original'):
        self.s.record('p','t',self.r,'case',outcome,artifact,'runner')
    def test_replacement_preserves_bytes(self):
        self.record(); self.record('fail',b'new'); self.assertEqual([r['artifact'] for r in self.s.archived_evidence('p','t')],[b'original',b'new']); self.assertTrue(self.s.verify_history('p')['ok'])
    def test_reopen_preserves_archive(self):
        self.record(); self.s.reopen('p','t','owner'); self.assertEqual(len(self.s.archived_evidence('p','t')),1); self.assertTrue(self.s.verify_history('p')['ok'])
    def test_version_return_requires_fresh_evidence(self):
        self.record(); self.s.revise('p','t','b'*64,'owner'); self.s.revise('p','t',self.r,'owner'); self.s.approve('p','t',self.r,'owner')
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')
        self.assertEqual(len(self.s.archived_evidence('p','t')),1)
    def test_revoke_requires_fresh_evidence(self):
        self.record(); self.s.revoke('p','t','owner'); self.s.approve('p','t',self.r,'owner')
        with self.assertRaises(ValueError): self.s.accept('p','t',self.r,'owner')
    def test_append_guards(self):
        self.record()
        for sql in ('DELETE FROM history_event','UPDATE history_event SET actor="x"','DELETE FROM evidence_history','UPDATE evidence_history SET artifact=X\'00\''):
            with self.assertRaises(sqlite3.DatabaseError):
                with self.s.tx() as c: c.execute(sql)
    def test_external_head(self):
        head=self.s.verify_history('p')['head']; self.record(); self.assertFalse(self.s.verify_history('p',head)['ok']); self.assertTrue(self.s.verify_history('p')['ok'])
    def test_state_tamper(self):
        with self.s.tx() as c: c.execute('UPDATE task SET closed=1')
        self.assertIn('current_snapshot_mismatch',self.s.verify_history('p')['errors'])
    def test_archive_tamper(self):
        self.record()
        with self.s.tx() as c:
            c.execute('DROP TRIGGER guard_evidence_history_UPDATE'); c.execute("UPDATE evidence_history SET artifact=X'00'")
        self.assertIn('evidence_history:artifact_mismatch',self.s.verify_history('p')['errors'])
    def test_event_tamper(self):
        with self.s.tx() as c:
            c.execute('DROP TRIGGER guard_history_event_UPDATE'); c.execute("UPDATE history_event SET actor='forged' WHERE seq=1")
        self.assertFalse(self.s.verify_history('p')['ok'])
    def test_rollback_atomic(self):
        head=self.s.verify_history('p')['head']
        with self.assertRaises(ValueError): self.s.record('p','t',self.r,'case','pass',b'bad','')
        self.assertEqual(self.s.archived_evidence('p','t'),[]); self.assertTrue(self.s.verify_history('p',head)['ok'])
    def test_project_isolation(self):
        head=self.s.verify_history('p')['head']; self.s.create('q','t',self.r,['case'],'owner'); self.assertTrue(self.s.verify_history('p',head)['ok']); self.assertEqual(len(self.s.history_report('q')['events']),1)
    def test_restart(self):
        self.record(); head=self.s.verify_history('p')['head']; self.s=Store(self.path); self.assertTrue(self.s.verify_history('p',head)['ok'])
    def test_dependency_snapshot(self):
        self.s.create('p','d',self.r,['case'],'owner'); self.s.add_dependency('p','t','d','owner'); self.assertTrue(self.s.verify_history('p')['ok']); self.assertIn('required',self.s.history_report('p')['events'][-1]['snapshot'])

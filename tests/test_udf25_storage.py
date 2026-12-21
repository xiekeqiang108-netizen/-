import unittest,tempfile,sqlite3
from pathlib import Path
from contextlib import closing
from app.udf25.storage import StorageGuard,checkpoint,verify_checkpoint,migrate_candidate
from unittest.mock import patch

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.db'; self.s=StorageGuard(self.path,archive_limit=5,min_free=0)
        self.rev='a'*64; self.key=b'k'*32
        self.s.create('p','t',self.rev,['case'],'owner'); self.s.approve('p','t',self.rev,'owner')
    def test_checkpoint(self):
        self.assertTrue(verify_checkpoint(self.path,self.key,checkpoint(self.path,self.key)))
    def test_wrong_key(self):
        with self.assertRaises(ValueError): verify_checkpoint(self.path,b'x'*32,checkpoint(self.path,self.key))
    def test_receipt_tamper(self):
        head=self.s.verify_history('p')['head']; self.s.execute('p','req',head,'revoke',t='t',actor='owner')
        m=checkpoint(self.path,self.key)
        with closing(sqlite3.connect(self.path)) as c:
            c.execute("UPDATE command_receipt SET head='bad'"); c.commit()
        with self.assertRaises(ValueError): verify_checkpoint(self.path,self.key,m)
    def test_rollback_detection(self):
        old=checkpoint(self.path,self.key); self.s.revoke('p','t','owner')
        with self.assertRaises(ValueError): verify_checkpoint(self.path,self.key,old)
    def test_quota(self):
        self.s.record('p','t',self.rev,'case','pass',b'12345','owner')
        with self.assertRaises(ValueError): self.s.record('p','t',self.rev,'case','pass',b'1','owner')
        self.assertEqual(len(self.s.archived_evidence('p','t')),1)
    def test_disk(self):
        with patch('app.udf25.storage.shutil.disk_usage',return_value=type('Disk',(),{'free':0})()):
            with self.assertRaises(ValueError): self.s.record('p','t',self.rev,'case','pass',b'1','owner')
        self.assertEqual(self.s.archived_evidence('p','t'),[])
    def test_migrate(self):
        self.assertEqual(migrate_candidate(self.path),1); self.assertEqual(migrate_candidate(self.path),1)
        self.assertTrue(self.s.verify_history('p')['ok'])
    def test_unknown_version(self):
        with closing(sqlite3.connect(self.path)) as c: c.execute('PRAGMA user_version=99'); c.commit()
        with self.assertRaises(ValueError): migrate_candidate(self.path)
        with closing(sqlite3.connect(self.path)) as c: self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],99)
    def test_backup(self):
        dest=self.path.with_name('backup.db'); self.s.backup(dest)
        self.assertTrue(verify_checkpoint(dest,self.key,checkpoint(self.path,self.key)))

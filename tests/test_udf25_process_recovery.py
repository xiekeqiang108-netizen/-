import concurrent.futures
import multiprocessing
import os
import pathlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from app.udf25.commands import GuardedStore, validate_backup

REV = 'a' * 64

def submit(path, head, key):
    s = GuardedStore(path)
    try:
        return s.execute('p', key, head, 'approve', t='t', revision=REV, actor='owner')
    except ValueError as e:
        return str(e)

def crash(path, head, committed):
    s = GuardedStore(path)
    if committed:
        s.execute('p','crash',head,'approve',t='t',revision=REV,actor='owner')
        os._exit(23)
    with s.tx():
        s.execute('p','crash',head,'approve',t='t',revision=REV,actor='owner')
        os._exit(23)

class ProcessRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = pathlib.Path(tmp.name)/'test.db'
        self.s = GuardedStore(self.path)
        self.s.create('p','t',REV,['case'],'owner')
        self.head = self.s.verify_history('p')['head']
    def parallel(self, keys):
        with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
            return [f.result(timeout=30) for f in [pool.submit(submit,self.path,self.head,k) for k in keys]]
    def test_process_same_request(self):
        results=self.parallel(['same']*16)
        self.assertTrue(all(isinstance(r,dict) for r in results))
        self.assertEqual(sum(not r['replayed'] for r in results),1)
        self.assertEqual(len(self.s.history_report('p')['events']),2)
    def test_process_stale_conflict(self):
        results=self.parallel([str(i) for i in range(16)])
        self.assertEqual(sum(isinstance(r,dict) for r in results),1)
        self.assertEqual(results.count('stale project head'),15)
        self.assertTrue(self.s.verify_history('p')['ok'])
    def run_crash(self, committed):
        p=multiprocessing.get_context('spawn').Process(target=crash,args=(self.path,self.head,committed))
        p.start(); p.join(15)
        if p.is_alive(): p.kill(); p.join(); self.fail('child timeout')
        self.assertEqual(p.exitcode,23)
    def retry(self):
        return submit(self.path,self.head,'crash')
    def test_crash_before_commit(self):
        self.run_crash(False)
        self.assertEqual(self.s.verify_history('p')['head'],self.head)
        self.assertFalse(self.retry()['replayed'])
    def test_crash_after_commit(self):
        self.run_crash(True)
        self.assertTrue(self.retry()['replayed'])
        self.assertEqual(len(self.s.history_report('p')['events']),2)
    def test_backup_recovery_after_crash(self):
        self.run_crash(True)
        dest=self.path.with_name('backup.db'); self.s.backup(dest)
        self.assertEqual(validate_backup(dest),{'p':self.s.verify_history('p')['head']})
        self.assertTrue(submit(dest,self.head,'crash')['replayed'])
    def test_lock_failure_no_partial_write(self):
        with closing(sqlite3.connect(self.path,timeout=0.05)) as blocker:
            blocker.execute('BEGIN IMMEDIATE')
            with closing(sqlite3.connect(self.path,timeout=0.05)) as contender:
                with self.assertRaises(sqlite3.OperationalError): contender.execute('BEGIN IMMEDIATE')
            blocker.rollback()
        self.assertEqual(self.s.verify_history('p')['head'],self.head)
        self.assertFalse(self.retry()['replayed'])

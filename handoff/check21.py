"""Companion tests, use temporary files only."""
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import udf21 as u
from index21 import scan, graph, impact, refresh, fingerprint


class LocalIndex(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cache=self.root/'.udf21'
        for d in ['app','tests','trial20p','projects','backups']:
            (self.root/d).mkdir()
        self.put('app/base.py','def core(): return 1')
        self.put('app/client.py','from .base import core')
        self.put('tests/test_client.py','from app import client')
    def put(self,path,text):
        (self.root/path).write_text(text,encoding='utf8')
    def test_incremental(self):
        files,_,_=scan(self.root,{})
        self.assertEqual(scan(self.root,files)[1],0)
        self.put('app/base.py','def renamed(): return 1')
        new,n,_=scan(self.root,files)
        self.assertEqual(n,1)
        self.assertNotEqual(fingerprint(files),fingerprint(new))
        self.assertEqual(new['app/base.py']['symbols'][0][0],'renamed')
    def test_delete_transitive(self):
        before,_,_=scan(self.root,{})
        (self.root/'app/base.py').unlink()
        after,_,_=scan(self.root,before)
        d,_=impact(graph(before),graph(after),['app/base.py'])
        self.assertEqual(d['tests/test_client.py'],2)
        plan=u.choose(after,before,graph(after),[],'receipt',[])
        self.assertIn('增删或改名',plan['full_reasons'])
    def test_cyclic(self):
        d,_=impact({},dict(x={'y'},y={'x'}),['x'])
        self.assertEqual(d,{'x':0,'y':1})
    def test_skip_runtime(self):
        for d in ['trial20p','backups','projects']:
            self.put(d+'/test.py','raise Exception')
        self.assertEqual(len(scan(self.root,{})[0]),3)
    def test_bad_syntax(self):
        self.put('app/base.py','bad syntax')
        f,g,n,errors=refresh(self.root,self.cache)
        self.assertIn('app/base.py',errors)
        self.assertIn('app/base.py',scan(self.root,f)[2])
    def test_no_literals(self):
        self.put('app/base.py','key="do not copy me"')
        refresh(self.root,self.cache)
        self.assertNotIn('do not copy me',(self.cache/'index.json').read_text())
    def test_changed_after_baseline(self):
        before,_,_=scan(self.root,{})
        self.put('app/base.py','x=0')
        files,g,_,err=refresh(self.root,self.cache)
        again,g,n,err=refresh(self.root,self.cache)
        self.assertEqual(n,0)
        self.assertEqual(u.choose(again,before,g,[],'receipt',err)['changed'],['app/base.py'])
    def test_risk(self):
        self.put('app/db.py','x=3')
        f,_,_=scan(self.root,{})
        self.assertIn('关键路径',u.choose(f,f,graph(f),['app/db.py'],'receipt',[])['full_reasons'])
    def test_no_coverage(self):
        with self.assertRaises(ValueError):
            u.run_checks(dict(tests=[],issues=[]),self.cache)
    def test_private(self):
        self.assertTrue(u.filtered('password=abcdefghij'))
        self.assertTrue(u.filtered('foo@example.com'))
    def test_budget_all(self):
        for key in u.TOPICS:
            plan=dict(topic=key,revision='1'*64,via={},tests=['x']*30,changed=['a']*30,distance={},full_reasons=[])
            for budget in [1024,1600,3200]:
                text=u.packet(plan,budget,[])
                self.assertLessEqual(len(text.encode()),budget)
                self.assertIn('UDF 21',text)
    def test_javascript(self):
        self.put('app/x.js','function handle(){}')
        self.put('tests/check.cjs',"require('../app/x.js')")
        files,_,_=scan(self.root,{})
        self.assertIn('app/x.js',graph(files)['tests/check.cjs'])
    def test_mismatch(self):
        f,_,_=scan(self.root,{})
        with self.assertRaises(ValueError):u.choose(f,f,graph(f),['../../other.py'],'receipt',[])

if __name__=='__main__':unittest.main()

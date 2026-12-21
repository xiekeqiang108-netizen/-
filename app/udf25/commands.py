"""Trusted integration candidate: atomic optimistic concurrency and retry receipts.
Not an authentication boundary. Use one GuardedStore per worker.
"""
import hashlib, json, sqlite3, threading, os, tempfile
from pathlib import Path
from contextlib import contextmanager, closing
from .store import Store
from . import history

class GuardedStore(Store):
    def __init__(self,path):
        self.local=threading.local()
        super().__init__(path)
        with self.tx() as c:
            c.execute('CREATE TABLE IF NOT EXISTS command_receipt(project TEXT, request_id TEXT, fingerprint TEXT NOT NULL, head TEXT NOT NULL, PRIMARY KEY(project,request_id))')
    @contextmanager
    def tx(self):
        active=getattr(self.local,'connection',None)
        if active is not None:
            yield active
        else:
            with super().tx() as c:
                self.local.connection=c
                try: yield c
                finally: self.local.connection=None
    def execute(self,project,request_id,expected_head,action,**args):
        if action not in {'create','add_dependency','revise','approve','revoke','record','accept','close','reopen'}: raise ValueError('unsupported action')
        if not isinstance(request_id,str) or not 1<=len(request_id)<=128: raise ValueError('invalid request id')
        if not isinstance(expected_head,str) or len(expected_head)!=64: raise ValueError('expected head required')
        if 'p' in args: raise ValueError('project override forbidden')
        encoded={k:({'bytes_sha256':hashlib.sha256(v).hexdigest()} if isinstance(v,bytes) else v) for k,v in args.items()}
        fingerprint=history.digest([action,expected_head,encoded])
        with self.tx() as c:
            self.require_integrity(c,project)
            prior=c.execute('SELECT * FROM command_receipt WHERE project=? AND request_id=?',(project,request_id)).fetchone()
            if prior:
                if prior['fingerprint']!=fingerprint: raise ValueError('request id conflict')
                return {'head':prior['head'],'replayed':True}
            actual=history.verify(c,project)['head']
            if actual!=expected_head: raise ValueError('stale project head')
            getattr(self,action)(project,**args)
            result=history.verify(c,project)
            if not result['ok']: raise ValueError('post-write integrity failure')
            c.execute('INSERT INTO command_receipt VALUES(?,?,?,?)',(project,request_id,fingerprint,result['head']))
            return {'head':result['head'],'replayed':False}

    def backup(self,destination):
        """Consistent SQLite copy, verified before publishing; never overwrite."""
        dest=Path(destination)
        if dest.exists(): raise FileExistsError(dest)
        fd,name=tempfile.mkstemp(prefix='.udf-backup-',dir=dest.parent); os.close(fd)
        try:
            with closing(sqlite3.connect(self.path)) as src, closing(sqlite3.connect(name)) as dst:
                src.backup(dst)
            validate_backup(name)
            # exclusive publication without overwriting a concurrently created file
            os.link(name,dest)
        finally:
            os.unlink(name)
        return dest

def validate_backup(path,expected_heads=None):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('SQLite integrity failure')
        projects={r[0] for r in c.execute('SELECT project FROM task UNION SELECT project FROM history_event UNION SELECT project FROM evidence UNION SELECT project FROM evidence_history UNION SELECT project FROM dep UNION SELECT project FROM audit')}
        heads={p:history.verify(c,p) for p in projects}
        if any(not v['ok'] for v in heads.values()): raise ValueError('project history integrity failure')
        result={p:v['head'] for p,v in heads.items()}
        if expected_heads is not None and result!=expected_heads: raise ValueError('backup head mismatch')
        return result

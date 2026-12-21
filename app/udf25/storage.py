"""Offline authenticated checkpoints and storage guard. Key must be held externally."""
import hashlib, hmac, json, sqlite3, shutil, os
from pathlib import Path
from contextlib import closing
from .commands import GuardedStore, validate_backup
from . import history


def checkpoint(path, key):
    if not isinstance(key, bytes) or len(key)<32: raise ValueError('external key must be at least 32 bytes')
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        c.execute('BEGIN')
        return checkpoint_connection(c,key)

def checkpoint_connection(c,key):
    if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('SQLite integrity failure')
    projects={r[0] for r in c.execute('SELECT project FROM task UNION SELECT project FROM history_event UNION SELECT project FROM evidence UNION SELECT project FROM evidence_history UNION SELECT project FROM dep UNION SELECT project FROM audit UNION SELECT project FROM command_receipt')}
    heads={p:history.verify(c,p) for p in projects}
    if any(not v['ok'] for v in heads.values()): raise ValueError('history integrity failure')
    payload={'format':1,'schema':c.execute('PRAGMA user_version').fetchone()[0], 'heads':{p:v['head'] for p,v in heads.items()},'receipts':[list(r) for r in c.execute('SELECT * FROM command_receipt ORDER BY project,request_id')], 'audit':[list(r) for r in c.execute('SELECT * FROM audit ORDER BY seq')]}
    return {'payload':payload,'mac':hmac.new(key,history.canonical(payload).encode(),hashlib.sha256).hexdigest()}

def verify_checkpoint(path,key,manifest):
    actual=checkpoint(path,key)
    if not hmac.compare_digest(actual['mac'],manifest['mac']) or actual['payload']!=manifest['payload']: raise ValueError('checkpoint mismatch')
    return True


class StorageGuard(GuardedStore):
    def __init__(self,path,*,archive_limit=64*1024*1024,min_free=128*1024*1024):
        if archive_limit<1 or min_free<0: raise ValueError('invalid limits')
        self.archive_limit=archive_limit; self.min_free=min_free
        super().__init__(path)
    def record(self,p,t,revision,name,outcome,artifact,actor):
        with self.tx() as c:
            if not isinstance(artifact,bytes): raise ValueError('invalid artifact')
            used=c.execute('SELECT COALESCE(SUM(length(artifact)),0) FROM evidence_history').fetchone()[0]
            if used+len(artifact)>self.archive_limit: raise ValueError('archive quota exceeded')
            if shutil.disk_usage(Path(self.path).resolve().parent).free<self.min_free+2*len(artifact): raise ValueError('disk reserve too low')
            return super().record(p,t,revision,name,outcome,artifact,actor)


def migrate_candidate(path, *, _before_commit=None):
    """Explicit migration of candidate schema only; never call on original UDF DB."""
    validate_backup(path)
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True)) as c:
        c.execute('BEGIN IMMEDIATE')
        try:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            if version not in (0,1): raise ValueError('unknown schema version')
            expected={'task','dep','evidence','audit','evidence_history','history_event','command_receipt'}
            actual={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if actual!=expected: raise ValueError('not candidate schema')
            if version==0:
                c.execute('CREATE INDEX IF NOT EXISTS idx_history_project_seq ON history_event(project,seq)')
                c.execute('CREATE INDEX IF NOT EXISTS idx_archive_project_seq ON evidence_history(project,seq)')
                c.execute('PRAGMA user_version=1')
            if _before_commit is not None: _before_commit()
            c.commit()
        except BaseException:
            c.rollback(); raise
    return 1

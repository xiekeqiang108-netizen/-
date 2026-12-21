"""Candidate local persistence adapter. Call only behind trusted authorization.
No integration with existing UDF schema; never point at production database.
"""
import sqlite3, hashlib, json, re
from contextlib import contextmanager
from . import history
from .acceptance import Gate, Evidence, Outcome, evaluate

SCHEMA = '''
CREATE TABLE IF NOT EXISTS task(project TEXT, id TEXT, revision TEXT NOT NULL, cases TEXT NOT NULL, approved TEXT, accepted TEXT, closed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(project,id));
CREATE TABLE IF NOT EXISTS dep(project TEXT, task TEXT, required TEXT, PRIMARY KEY(project,task,required));
CREATE TABLE IF NOT EXISTS evidence(project TEXT, task TEXT, revision TEXT, name TEXT, outcome TEXT, digest TEXT, artifact BLOB, PRIMARY KEY(project,task,revision,name));
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, project TEXT, task TEXT, actor TEXT, action TEXT, detail TEXT, time TEXT DEFAULT CURRENT_TIMESTAMP);
'''
class Store:
    def __init__(self, path):
        self.path=path
        with self.tx() as c:
            legacy = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_event'").fetchone() is None
            for sql in (SCHEMA+history.SCHEMA).strip().split(';'):
                if sql.strip(): c.execute(sql)
            for table in ('history_event','evidence_history'):
                for op in ('UPDATE','DELETE'):
                    c.execute(f"CREATE TRIGGER IF NOT EXISTS guard_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'append only'); END")
            # Explicit baseline for pre-existing databases, never invent earlier history.
            for row in (c.execute('SELECT DISTINCT project FROM task WHERE project NOT IN (SELECT project FROM history_event)').fetchall() if legacy else []):
                p=row[0]
                c.execute('INSERT INTO evidence_history(project,task,revision,name,outcome,digest,artifact) SELECT project,task,revision,name,outcome,digest,artifact FROM evidence WHERE project=?',(p,))
                history.append(c,p,'','migration','baseline','prior history not reconstructed')
    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        try:
            c.execute('BEGIN IMMEDIATE'); yield c; c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()
    def require_integrity(self,c,p):
        exists=any(c.execute(f'SELECT 1 FROM {table} WHERE project=? LIMIT 1',(p,)).fetchone() for table in ('task','dep','evidence','evidence_history','history_event','audit'))
        if exists and not history.verify(c,p)['ok']:
            raise ValueError('project integrity check failed; writes blocked')
    def row(self,c,p,t):
        r=c.execute('SELECT * FROM task WHERE project=? AND id=?',(p,t)).fetchone()
        if r is None: raise ValueError('unknown task')
        return r
    def log(self,c,p,t,actor,action,detail=''):
        if not isinstance(actor,str) or not actor.strip(): raise ValueError('actor required')
        c.execute('INSERT INTO audit(project,task,actor,action,detail) VALUES(?,?,?,?,?)',(p,t,actor,action,detail))
        history.append(c,p,t,actor,action,detail)
    def invalidate(self,c,p,t):
        # Reopen transitive dependents as well, invalidating their human acceptance.
        c.execute('''WITH RECURSIVE affected(id) AS (SELECT ? UNION SELECT d.task FROM dep d JOIN affected a ON d.required=a.id WHERE d.project=?) UPDATE task SET closed=0,accepted=NULL WHERE project=? AND id IN (SELECT id FROM affected)''',(t,p,p))
    def create(self,p,t,revision,cases,actor):
        cases=tuple(cases)
        if not p or not t or not re.fullmatch('[0-9a-f]{64}',revision) or not cases or any(not isinstance(x,str) or not x.strip() for x in cases) or len(set(cases))!=len(cases): raise ValueError('invalid task')
        with self.tx() as c:
            self.require_integrity(c,p)
            c.execute('INSERT INTO task(project,id,revision,cases) VALUES(?,?,?,?)',(p,t,revision,json.dumps(cases)))
            self.log(c,p,t,actor,'create',revision)
    def add_dependency(self,p,t,d,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            self.row(c,p,t); self.row(c,p,d)
            cycle=c.execute('''WITH RECURSIVE reach(id) AS (SELECT ? UNION SELECT dep.required FROM dep JOIN reach ON dep.task=reach.id WHERE dep.project=?) SELECT 1 FROM reach WHERE id=?''',(d,p,t)).fetchone()
            if cycle: raise ValueError('dependency cycle')
            c.execute('INSERT INTO dep VALUES(?,?,?)',(p,t,d)); self.invalidate(c,p,t)
            c.execute('UPDATE task SET approved=NULL WHERE project=? AND id=?',(p,t)); self.log(c,p,t,actor,'dependency',d)
    def revise(self,p,t,revision,actor):
        if not re.fullmatch('[0-9a-f]{64}',revision): raise ValueError('invalid revision')
        with self.tx() as c:
            self.require_integrity(c,p)
            r=self.row(c,p,t)
            if r['revision']==revision: return
            self.invalidate(c,p,t)
            c.execute('UPDATE task SET revision=?,approved=NULL WHERE project=? AND id=?',(revision,p,t))
            c.execute('DELETE FROM evidence WHERE project=? AND task=?',(p,t))
            self.log(c,p,t,actor,'revise',revision)
    def approve(self,p,t,revision,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            if self.row(c,p,t)['revision']!=revision: raise ValueError('stale revision')
            c.execute('UPDATE task SET approved=? WHERE project=? AND id=?',(revision,p,t)); self.log(c,p,t,actor,'approve',revision)
    def revoke(self,p,t,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            self.row(c,p,t); self.invalidate(c,p,t); c.execute('UPDATE task SET approved=NULL WHERE project=? AND id=?',(p,t))
            c.execute('DELETE FROM evidence WHERE project=? AND task=?',(p,t)); self.log(c,p,t,actor,'revoke')
    def record(self,p,t,revision,name,outcome,artifact,actor):
        outcome=Outcome(outcome)
        if not isinstance(artifact,bytes) or not artifact or len(artifact)>1024*1024: raise ValueError('invalid artifact')
        with self.tx() as c:
            self.require_integrity(c,p)
            r=self.row(c,p,t)
            if r['revision']!=revision or r['approved']!=revision or name not in json.loads(r['cases']): raise ValueError('stale or unapproved evidence')
            digest=hashlib.sha256(artifact).hexdigest()
            c.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?) ON CONFLICT(project,task,revision,name) DO UPDATE SET outcome=excluded.outcome,digest=excluded.digest,artifact=excluded.artifact',(p,t,revision,name,outcome.value,digest,artifact))
            c.execute('INSERT INTO evidence_history(project,task,revision,name,outcome,digest,artifact) VALUES(?,?,?,?,?,?,?)',(p,t,revision,name,outcome.value,digest,artifact))
            self.invalidate(c,p,t); self.log(c,p,t,actor,'evidence',name+':'+digest)
    def decision(self,c,p,t,accept=False):
        r=self.row(c,p,t); rev=r['revision']; deps=c.execute('SELECT required FROM dep WHERE project=? AND task=?',(p,t)).fetchall()
        names=tuple(d[0] for d in deps); closed={d for d in names if self.row(c,p,d)['closed'] and self.row(c,p,d)['revision']==rev}
        ev=[]
        for e in c.execute('SELECT * FROM evidence WHERE project=? AND task=? AND revision=?',(p,t,rev)):
            if hashlib.sha256(e['artifact']).hexdigest()==e['digest']:
                ev.append(Evidence(p,t,rev,e['name'],Outcome(e['outcome']),e['digest']))
        return evaluate(Gate(p,t,rev,tuple(json.loads(r['cases'])),names),ev,approved_revision=r['approved'],human_accepted_revision=rev if accept else r['accepted'],closed_dependencies=closed)
    def accept(self,p,t,revision,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            if self.row(c,p,t)['revision']!=revision: raise ValueError('stale revision')
            d=self.decision(c,p,t,True)
            if not d.allowed: raise ValueError(d.reasons)
            c.execute('UPDATE task SET accepted=? WHERE project=? AND id=?',(revision,p,t)); self.log(c,p,t,actor,'accept',revision)
    def close(self,p,t,revision,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            if self.row(c,p,t)['revision']!=revision: raise ValueError('stale revision')
            d=self.decision(c,p,t)
            if not d.allowed: raise ValueError(d.reasons)
            c.execute('UPDATE task SET closed=1 WHERE project=? AND id=?',(p,t)); self.log(c,p,t,actor,'close',revision)
    def reopen(self,p,t,actor):
        with self.tx() as c:
            self.require_integrity(c,p)
            self.row(c,p,t); self.invalidate(c,p,t)
            c.execute('DELETE FROM evidence WHERE project=? AND task=? AND revision=(SELECT revision FROM task WHERE project=? AND id=?)',(p,t,p,t)); self.log(c,p,t,actor,'reappeared')
    def status(self,p,t):
        with self.tx() as c: return dict(self.row(c,p,t))

    def verify_history(self,p,expected_head=None):
        with self.tx() as c: return history.verify(c,p,expected_head)
    def history_report(self,p):
        with self.tx() as c:
            return {'integrity':history.verify(c,p), 'events':[dict(r) for r in c.execute('SELECT * FROM history_event WHERE project=? ORDER BY seq',(p,))]}
    def archived_evidence(self,p,t):
        with self.tx() as c:
            self.row(c,p,t)
            return [dict(r) for r in c.execute('SELECT * FROM evidence_history WHERE project=? AND task=? ORDER BY seq',(p,t))]

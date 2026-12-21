"""Local tamper-evident history; not a security boundary against database owners."""
import hashlib, json

SCHEMA = '''
CREATE TABLE IF NOT EXISTS evidence_history(seq INTEGER PRIMARY KEY, project TEXT NOT NULL, task TEXT NOT NULL, revision TEXT NOT NULL, name TEXT NOT NULL, outcome TEXT NOT NULL, digest TEXT NOT NULL, artifact BLOB NOT NULL, time TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS history_event(seq INTEGER PRIMARY KEY, project TEXT NOT NULL, task TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL, snapshot TEXT NOT NULL, previous TEXT NOT NULL, digest TEXT NOT NULL);
'''

def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def digest(obj):
    return hashlib.sha256(canonical(obj).encode('utf-8')).hexdigest()

def snapshot(c,p):
    return canonical({
        'tasks':[dict(r) for r in c.execute('SELECT * FROM task WHERE project=? ORDER BY id',(p,))],
        'dependencies':[dict(r) for r in c.execute('SELECT * FROM dep WHERE project=? ORDER BY task,required',(p,))],
        'current_evidence':[dict(r) for r in c.execute('SELECT project,task,revision,name,outcome,digest FROM evidence WHERE project=? ORDER BY task,revision,name',(p,))],
        'archive':[dict(r) for r in c.execute('SELECT seq,project,task,revision,name,outcome,digest,time FROM evidence_history WHERE project=? ORDER BY seq',(p,))],
    })

def append(c,p,t,actor,action,detail):
    last=c.execute('SELECT digest FROM history_event WHERE project=? ORDER BY seq DESC LIMIT 1',(p,)).fetchone()
    previous=last[0] if last else '0'*64
    payload=[p,t,actor,action,detail,snapshot(c,p),previous]
    c.execute('INSERT INTO history_event(project,task,actor,action,detail,snapshot,previous,digest) VALUES(?,?,?,?,?,?,?,?)',(*payload,digest(payload)))

def verify(c,p,expected_head=None):
    previous='0'*64; errors=[]; last=None
    for r in c.execute('SELECT * FROM history_event WHERE project=? ORDER BY seq',(p,)):
        payload=[r[k] for k in ('project','task','actor','action','detail','snapshot','previous')]
        if r['previous']!=previous or digest(payload)!=r['digest']: errors.append('event_chain:'+str(r['seq']))
        previous=r['digest']; last=r
    if last is None: errors.append('missing_history')
    elif last['snapshot']!=snapshot(c,p): errors.append('current_snapshot_mismatch')
    for table in ('evidence','evidence_history'):
        for r in c.execute(f'SELECT digest,artifact FROM {table} WHERE project=?',(p,)):
            if hashlib.sha256(r['artifact']).hexdigest()!=r['digest']: errors.append(table+':artifact_mismatch')
    if expected_head is not None and previous!=expected_head: errors.append('external_head_mismatch')
    return {'ok':not errors,'errors':errors,'head':previous}

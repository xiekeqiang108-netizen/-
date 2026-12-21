"""Candidate review workspace: immutable ZIP snapshots, not an execution sandbox.
Trusted host must supply authenticated actor, current task resolver and authorization.
Never expose this class directly to untrusted clients or point it at the UDF database.
"""
import hashlib, io, json, re, sqlite3, stat, zipfile
from pathlib import PurePosixPath
from contextlib import contextmanager

MAX_BYTES = 8 * 1024 * 1024
HEX = re.compile(r'[0-9a-f]{64}')
ALLOWED = {'.py','.js','.ts','.html','.css','.json','.toml','.md','.txt','.yaml','.yml','.sql'}

def sha(data): return hashlib.sha256(data).hexdigest()

def inventory(blob):
    if not isinstance(blob, bytes) or not blob or len(blob)>MAX_BYTES: raise ValueError('invalid snapshot size')
    seen=set(); files={}; total=0
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if len(z.infolist())>2000: raise ValueError('too many entries')
        for e in z.infolist():
            n=e.filename; raw=e.orig_filename; p=PurePosixPath(n); mode=e.external_attr>>16
            # Windows 的 zipfile 会把原始名称中的反斜杠规范化为斜杠，这里按原始名称统一拒绝。
            if raw != n or '\\' in raw or not n or p.is_absolute() or '\\' in n or ':' in n or any(x in ('','.','..') for x in n.rstrip('/').split('/')) or any(x.startswith('.') or x.casefold() in {'venv','node_modules','__pycache__'} or x.endswith((' ','.')) or re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',x,re.I) for x in p.parts) or stat.S_ISLNK(mode): raise ValueError('unsafe path')
            k=str(p).casefold()
            if k in seen: raise ValueError('duplicate path')
            seen.add(k)
            if e.is_dir(): continue
            if stat.S_IFMT(mode) not in (0,stat.S_IFREG) or p.suffix.lower() not in ALLOWED: raise ValueError('unsupported file')
            total+=e.file_size
            if total>MAX_BYTES or e.file_size>1024*1024: raise ValueError('expanded limit')
            files[n]=sha(z.read(e))
    if not files: raise ValueError('empty snapshot')
    paths={p.casefold() for p in files}
    if any(str(parent).casefold() in paths for n in files for parent in PurePosixPath(n).parents): raise ValueError('file directory conflict')
    return files

class Workspace:
    def __init__(self,path,resolve,authorize):
        self.path=path; self.resolve=resolve; self.authorize=authorize
        with self.tx() as c:
            c.execute('CREATE TABLE IF NOT EXISTS candidate_workspace(project TEXT, task TEXT, binding TEXT, baseline TEXT, revision TEXT, snapshot BLOB, actor TEXT, PRIMARY KEY(project,task,binding,revision))')
    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=5)
        try:
            c.execute('BEGIN IMMEDIATE'); yield c; c.commit()
        except BaseException: c.rollback(); raise
        finally: c.close()
    def binding(self,project,task,actor):
        if not self.authorize(actor,project,'workspace_review'): raise PermissionError('denied')
        r=self.resolve(project,task)
        if not r or r.get('project')!=project or r.get('task')!=task or r.get('current') is not True or r.get('execution_allowed') is not False or r.get('closed') is not False: raise ValueError('invalid current task')
        vals=[r.get(x) for x in ('baseline','review','spec')]
        if any(not isinstance(v,str) or not HEX.fullmatch(v) for v in vals): raise ValueError('invalid fingerprints')
        return sha(json.dumps([project,task,*vals],ensure_ascii=False,separators=(',',':')).encode()),vals[0]
    def preview(self,project,task,actor,baseline,candidate):
        b,base=self.binding(project,task,actor)
        if sha(baseline)!=base: raise ValueError('baseline mismatch')
        old=inventory(baseline); new=inventory(candidate)
        diff={k:('added' if k not in old else 'deleted' if k not in new else 'changed') for k in sorted(old.keys()|new.keys()) if old.get(k)!=new.get(k)}
        if not diff: raise ValueError('no content changes')
        revision=sha(candidate)
        approval=sha(json.dumps([b,actor,revision],ensure_ascii=False,separators=(',',':')).encode())
        return dict(binding=b,baseline=base,revision=revision,diff=diff,approval=approval,execution_allowed=False)
    def save(self,project,task,actor,baseline,candidate,approval):
        # Host must serialize source task mutations with this call; separate DB cannot provide cross-store atomicity.
        with self.tx() as c:
            r=self.preview(project,task,actor,baseline,candidate)
            if approval!=r['approval']: raise ValueError('stale approval')
            c.execute('INSERT INTO candidate_workspace VALUES(?,?,?,?,?,?,?)',(project,task,r['binding'],r['baseline'],r['revision'],candidate,actor))
        return r
    def read(self,project,task,actor,revision):
        b,base=self.binding(project,task,actor)
        with self.tx() as c:
            row=c.execute('SELECT baseline,snapshot FROM candidate_workspace WHERE project=? AND task=? AND binding=? AND revision=?',(project,task,b,revision)).fetchone()
            if not row or row[0]!=base or sha(row[1])!=revision: raise ValueError('missing or invalid snapshot')
            inventory(row[1]); return row[1]

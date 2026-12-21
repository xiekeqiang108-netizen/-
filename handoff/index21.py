"""Metadata only. Scan first-party source, never import a scanned module."""
import ast
from collections import defaultdict, deque
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from app.project_graph import summarize

EXT={'.py','.js','.cjs','.mjs','.html','.css','.ps1','.bat','.sql','.ts','.tsx','.jsx'}
SKIP={'node_modules','data','backups','projects','trial20p','.venv','__pycache__','vendor','dist','build','sandbox_runs'}
VERSION=1

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def write(path, value):
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf8',newline='\n') as f:
        f.write(value)
    os.replace(f.name,path)

def dump(path,obj):
    write(path,json.dumps(obj,ensure_ascii=False,sort_keys=True))

def parse(path,raw):
    text=raw.decode('utf-8-sig')
    refs=set()
    symbols=[]
    quality='imports'
    if path.endswith('.py'):
        tree=ast.parse(text)
        package=path.split('/')[:-1]
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                symbols.append([n.name,n.lineno,n.end_lineno])
            if isinstance(n,ast.Import):
                refs.update(x.name.replace('.','/') for x in n.names)
            if isinstance(n,ast.ImportFrom):
                bits=package[:len(package)-n.level+1] if n.level else []
                prefix='/'.join(bits+(n.module.split('.') if n.module else []))
                if prefix: refs.add(prefix)
                refs.update((prefix+'/'+x.name).strip('/') for x in n.names)
            if isinstance(n,ast.Call) and (getattr(n.func,'id','')=='__import__' or getattr(n.func,'attr','')=='import_module'):
                quality='dynamic'
    else:
        quality='heuristic'
        for i,line in enumerate(text.splitlines(),1):
            for m in re.finditer(r'\bfunction\s+(\w+)\s*\(',line):
                symbols.append([m[1],i,i])
        for m in re.finditer(r"""(?:require\s*\(|from\s+|import\s*\(?|src=|href=)\s*['"]([./][^'"?#]+)""",text):
            value=m[1]
            if value.startswith('/static/'):
                refs.add('app'+value)
            else:
                refs.add(os.path.normpath(os.path.join(os.path.dirname(path),value)).replace('\\','/'))
    return dict(refs=sorted(refs),symbols=symbols,coverage=quality)

def scan(root,old):
    files={}
    issues=[]
    changed=0
    def visit(folder):
        nonlocal changed
        for p in sorted(folder.iterdir()):
            name=p.relative_to(root).as_posix()
            if p.name.startswith('.') or p.name in SKIP: continue
            if p.is_symlink() or getattr(p,'is_junction',lambda:False)():
                issues.append(name)
                continue
            if p.is_dir():
                if folder!=root or p.name in ('app','scripts','tests','handoff','sandbox'):
                    visit(p)
                continue
            if p.suffix.lower() not in EXT and p.name not in ('requirements.txt','requirements-verification20.txt','topics.txt','Dockerfile','pyproject.toml','VERSION') and not p.name.startswith('requirements-'):continue
            if not p.is_file() or p.stat().st_size>1024*1024:
                issues.append(name)
                continue
            raw=p.read_bytes()
            h=sha(raw)
            if name in old and old[name]['hash']==h:
                files[name]=old[name]
                continue
            changed+=1
            try: meta=parse(name,raw)
            except (SyntaxError,UnicodeError,ValueError,RecursionError):
                meta=dict(coverage='error',refs=[],symbols=[])
            files[name]=dict(hash=h,size=len(raw),**meta)
    visit(root)
    issues.extend(k for k,v in files.items() if v['coverage']=='error')
    return files,changed,issues

def graph(files):
    g={k:set() for k in files}
    for path,row in files.items():
        for ref in row['refs']:
            for prefix in ('','tests/','handoff/'):
                for ext in ('','.py','/__init__.py','.js','.ts','.tsx','.cjs'):
                    target=prefix+ref+ext
                    if target!=path and target in files:
                        g[path].add(target)
    return g

def impact(before,after,seeds):
    rev=defaultdict(set)
    for g in (before,after):
        for child,parents in g.items():
            for parent in parents:rev[parent].add(child)
    distance=dict.fromkeys(seeds,0)
    via={}
    queue=deque(sorted(seeds))
    while queue:
        v=queue.popleft()
        for w in sorted(rev[v]):
            if w in distance:continue
            distance[w]=distance[v]+1
            via[w]=v
            queue.append(w)
    return distance,via

def fingerprint(files):
    return sha(json.dumps({k:v['hash'] for k,v in files.items()},sort_keys=True).encode())

def refresh(root,cache):
    db=cache/'index.json'
    old=json.loads(db.read_text(encoding='utf8')) if db.exists() else {}
    if old.get('version')!=VERSION:old={}
    files,count,issues=scan(root,old.get('files',{}))
    current=dict(version=VERSION,files=files)
    g=graph(files)
    info=summarize(g,{k:v['coverage'] for k,v in files.items()})
    dump(cache/'graph.json',info)
    dump(db,current)
    lines=['# 自动地图 · 仅列静态引用','文件 %s · 静态边 %s · 覆盖缺口 %s'%(len(files),len(info['edges']),len(issues)),
           '范围为底座开发源码。非 Python 仅做文本定位，动态调用、HTTP 路由和数据库关系需人工复核。','## 引用较多的文件']
    lines.extend(f"- {x['path']} · {x['direct_dependents']}" for x in info['most_referenced'][:12])
    lines+=['## 覆盖异常']+issues[:12]
    write(cache/'MAP.md','\n'.join(lines)+'\n')
    return files,g,count,issues

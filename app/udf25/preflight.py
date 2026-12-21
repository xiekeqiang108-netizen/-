"""Read-only integration inventory. Never imports or executes inspected code."""
import argparse, ast, hashlib, json, sqlite3, zipfile, stat
from pathlib import Path, PurePosixPath
from contextlib import closing

LIMIT=64*1024*1024

def inspect_zip(path):
    files=[]; routes=[]; models=[]; errors=[]; seen=set(); total=0
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if len(entries)>10000: raise ValueError('too many entries')
        for entry in entries:
            name=entry.filename; p=PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or stat.S_ISLNK(entry.external_attr>>16): raise ValueError('unsafe archive path')
            canonical=str(p).casefold()
            if canonical in seen: raise ValueError('duplicate archive path')
            seen.add(canonical)
            if entry.is_dir(): continue
            total+=entry.file_size
            if total>LIMIT: raise ValueError('archive exceeds inspection limit')
            if p.suffix!='.py' or any(x in {'.venv','venv','__pycache__','.git'} for x in p.parts): continue
            if entry.file_size>1024*1024: errors.append({'file':name,'reason':'oversize'}); continue
            raw=z.read(entry); files.append({'file':name,'sha256':hashlib.sha256(raw).hexdigest()})
            try: tree=ast.parse(raw,filename=name)
            except (SyntaxError,ValueError,UnicodeError): errors.append({'file':name,'reason':'parse_error'}); continue
            for node in ast.walk(tree):
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute) and dec.func.attr in {'get','post','put','patch','delete','api_route'} and dec.args and isinstance(dec.args[0],ast.Constant) and isinstance(dec.args[0].value,str):
                            routes.append({'file':name,'line':node.lineno,'method':dec.func.attr,'path':dec.args[0].value,'handler':node.name})
                if isinstance(node,ast.ClassDef):
                    for a in node.body:
                        if isinstance(a,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='__tablename__' for t in a.targets) and isinstance(a.value,ast.Constant) and isinstance(a.value.value,str): models.append({'file':name,'class':node.name,'table':a.value.value})
    return {'python_files':files,'route_candidates':routes,'model_candidates':models,'inspection_gaps':errors,'integration_approved':False}

def inspect_db(path):
    # Only a stopped, disposable database copy is accepted by operating procedure.
    p=Path(path).resolve(strict=True)
    if not p.is_file() or Path(str(p)+'-wal').exists() or Path(str(p)+'-journal').exists(): raise ValueError('use a stopped consistent database copy')
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True)) as c:
        c.execute('PRAGMA query_only=ON')
        if c.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise ValueError('database check failed')
        tables={}
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            tables[name]=[{'name':r[1],'type':r[2],'primary_key':r[5]} for r in c.execute('SELECT * FROM pragma_table_info(?)',(name,))]
        return {'user_version':c.execute('PRAGMA user_version').fetchone()[0],'tables':tables}

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('zip'); parser.add_argument('--db-copy'); parser.add_argument('--out',required=True); a=parser.parse_args()
    result=inspect_zip(a.zip)
    if a.db_copy: result['database']=inspect_db(a.db_copy)
    with open(a.out,'x',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)

if __name__=='__main__': main()

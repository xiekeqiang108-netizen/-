"""Offline source locator. No app imports, writes, network or subprocesses."""
import ast
from pathlib import Path
import re
import sys

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
TOPICS = {}
for line in (BASE / 'topics.txt').read_text(encoding='utf-8').splitlines():
    if line and not line.startswith('#'):
        key, title, files, tests = line.split('|')
        TOPICS[key] = (title, files.split(), tests.split())


def safe(name):
    path = ROOT / name
    if (not path.is_file() or path.resolve() != path or
        path.suffix not in {'.py','.js','.cjs','.bat','.ps1'} or
        (name != 'TRIAL_20P.bat' and name.split('/')[0] not in {'tests','scripts','app'})):
        raise ValueError('核对路径 '+name)
    return path


def symbols(path):
    code = path.read_text(encoding='utf-8-sig')
    if path.suffix == '.py':
        return {n.name:f'{n.lineno}-{n.end_lineno}' for n in ast.parse(code).body
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))}
    return {m[1]:str(i) for i,line in enumerate(code.splitlines(),1)
            if (m:=re.search(r'\bfunction\s+(\w+)\s*\(',line))}


def focus(key):
    title, sources, tests = TOPICS[key]
    result = [key+' · '+title]
    for spec in sources:
        name, _, names = spec.partition(':')
        path = safe(name)
        loc = ''
        if names:
            lookup = symbols(path)
            loc = ' '.join(f'{n}@{lookup[n]}' for n in names.split(','))
        result.append((name+' '+loc).strip())
    for ext, cmd in [('.py',r'.venv\Scripts\python.exe -m pytest -q --tb=short'),('.cjs','node --test')]:
        files = ['tests/'+name for name in tests if name.endswith(ext)]
        for path in files:
            safe(path)
        if files:
            result.append(cmd+' '+' '.join(files))
    return '\n'.join(result)


if __name__=='__main__':
    if len(sys.argv)==1:
        for k,v in TOPICS.items():
            print(k, v[0])
    elif sys.argv[1]=='--check':
        for k in TOPICS:
            focus(k)
        print('OK',len(TOPICS))
    elif sys.argv[1] in TOPICS:
        print(focus(sys.argv[1]))
    else:
        raise SystemExit('请用不带参数的命令查看主题')

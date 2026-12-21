"""Two independent pytest runs of trusted UDF code. Keep evidence outside project."""
import hashlib
import json
from pathlib import Path
import platform
import sys
import tempfile
from .test_supervisor import execute


def fingerprint(root):
    h = hashlib.sha256()
    for folder in ('app','scripts','tests'):
        for p in sorted((root/folder).rglob('*')):
            if p.suffix in {'.py','.js','.html','.cjs','.ps1','.css'} and p.is_file():
                h.update(p.relative_to(root).as_posix().encode()+b'\0')
                h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def summarize(path, result):
    ids = sorted(line.strip().replace('\\','/') for line in
                 (path/'collection.log').read_text(encoding='utf-8',errors='replace').splitlines()
                 if line.startswith(('tests/', 'tests\\')) and '::' in line)
    return dict(status=result['status'], collected=result['collected'], passed=result['passed'],
                skipped=result['skipped'], batches=len(result['batches']),
                inventory_ok=len(ids)==result['collected']>0,
                inventory=hashlib.sha256(json.dumps(ids).encode()).hexdigest(),
                evidence=hashlib.sha256((path/'report.json').read_bytes()).hexdigest())


def verify(root, out):
    initial = fingerprint(root)
    data = dict(platform=platform.system(),python=platform.python_version(),code=initial,
                build=json.loads((root/'BUILD_INFO.json').read_text(encoding='utf-8'))['build'],
                verified=False, unchanged=True)
    for mode,size in [('groups',20),('whole',sys.maxsize)]:
        print(mode, flush=True)
        path = out/mode
        report = execute(root,path,timeout=600,batch_size=size)
        data[mode] = summarize(path,report)
        data['unchanged'] &= fingerprint(root)==initial
        (out/'summary.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
        if not data['unchanged'] or any(not b.get('cleanup_confirmed') for b in [report['discovery'], *report['batches']]):
            return False
    a,b = data['groups'],data['whole']
    data['verified'] = (a['inventory']==b['inventory'] and b['batches']==1 and
                        all(x['inventory_ok'] and x['status']=='passed' and
                            x['passed']==x['collected'] and not x['skipped'] for x in (a,b)))
    (out/'summary.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    return data['verified']


if __name__=='__main__':
    dest=Path(tempfile.mkdtemp(prefix='udf-combined-'))
    print('Evidence:',dest,flush=True)
    success=verify(Path(__file__).resolve().parents[1],dest)
    print('PASS' if success else 'NOT VERIFIED',dest/'summary.json')
    sys.exit(0 if success else 1)

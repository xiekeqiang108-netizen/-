"""Offline, explicit allowlist source export from a clean committed project."""
import hashlib, json, re, zipfile, os, tempfile, subprocess, stat, io
from pathlib import Path
from .delivery import clean

ALLOWED={'.py','.js','.ts','.html','.css','.md','.txt','.json','.ini','.toml','.ps1','.bat'}
DENIED={'project_config.json','credentials.json','secrets.json','config.json','settings.json'}

def export(root, destination, files):
    root=Path(root); destination=Path(destination)
    if root.is_symlink() or getattr(root,'is_junction',lambda:False)(): raise ValueError('Linked root')
    root=root.resolve()
    if destination.resolve().is_relative_to(root): raise ValueError('Export outside project')
    commit=clean(root)
    if not files or len(files)>500 or len(set(x.casefold() for x in files))!=len(files): raise ValueError('Invalid file list')
    payload={}
    for name in files:
        parts=name.split('/')
        if any(not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',p) or p.endswith('.') or p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for p in parts): raise ValueError('Unsafe path')
        if any(re.search(r'secret|credential|token|password|private|^env$|^data$|^backups$',p,re.I) for p in parts) or parts[-1].lower() in DENIED or name.lower()=='release_manifest.json' or Path(name).suffix.lower() not in ALLOWED: raise ValueError('Sensitive or unsupported path')
        # Read committed blobs, not untracked or ignored workspace files.
        entry=subprocess.check_output(['git','-C',str(root),'ls-tree',commit,'--',name]).decode().strip()
        if not entry.startswith(('100644 blob ','100755 blob ')) or entry.split('\t')[-1]!=name: raise ValueError('Not a committed regular file')
        data=subprocess.check_output(['git','-C',str(root),'show',f'{commit}:{name}'])
        if len(data)>2_000_000 or b'\x00' in data: raise ValueError('Unsupported content')
        if re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{20,}|(?i:api[_-]?key|password|secret|token)\s*[=:]\s*[\"\'][^\"\'\r\n]{8,}',data): raise ValueError('Possible embedded credential')
        payload[name]=data
    if sum(map(len,payload.values()))>20_000_000: raise ValueError('Package too large')
    record={'commit':commit,'files':{k:hashlib.sha256(v).hexdigest() for k,v in sorted(payload.items())}}
    with destination.open('xb') as f:
        try:
            with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
                for k,v in sorted(payload.items()): z.writestr(k,v)
                z.writestr('release_manifest.json',json.dumps(record,indent=2))
        except Exception:
            # Preserve partial output for inspection; never overwrite another package.
            raise
    return record

def read_package(path, approved_sha256=None):
    """Bounded, non-executing verification shared by deployment and release checks."""
    path = Path(path)
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise ValueError('Linked package')
    with path.open('rb') as f:
        raw = f.read(25_000_001)
    if len(raw) > 25_000_000:
        raise ValueError('Package too large')
    digest = hashlib.sha256(raw).hexdigest()
    if approved_sha256 is not None and digest != approved_sha256:
        raise ValueError('Package approval mismatch')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        if not 2 <= len(infos) <= 501 or sum(i.file_size for i in infos) > 21_000_000:
            raise ValueError('Package limits exceeded')
        names = [i.filename for i in infos]
        if len(set(n.casefold() for n in names)) != len(names):
            raise ValueError('Duplicate paths')
        prefixes = {}
        reserved = {'install.bat','start.bat','deployment.json','release_manifest.json'}
        for i in infos:
            n = i.filename
            if i.is_dir() or i.file_size > 2_000_000 or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG) or i.flag_bits & 1:
                raise ValueError('Unsupported ZIP member')
            parts = n.split('/')
            for j,p in enumerate(parts,1):
                if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',p) or p.endswith('.') or p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{x}' for x in range(1,10)),*(f'LPT{x}' for x in range(1,10))}:
                    raise ValueError('Unsafe path')
                prefix = '/'.join(parts[:j]); key = prefix.casefold()
                if prefixes.setdefault(key,prefix) != prefix:
                    raise ValueError('Inconsistent directory casing')
            if n != 'release_manifest.json' and (parts[0].casefold() in reserved or Path(n).suffix.lower() not in ALLOWED or any(p.lower() in DENIED or re.search(r'secret|credential|token|password|private|^env$|^data$|^backups$|^_?venv$',p,re.I) for p in parts)):
                raise ValueError('Unsupported deployment path')
        lower = {n.casefold() for n in names}
        if any('/'.join(n.casefold().split('/')[:j]) in lower for n in names for j in range(1,len(n.split('/')))):
            raise ValueError('File directory collision')
        if 'release_manifest.json' not in names:
            raise ValueError('Missing manifest')
        record = json.loads(z.read('release_manifest.json'))
        if not isinstance(record,dict) or not isinstance(record.get('files'),dict) or set(record['files']) != set(names)-{'release_manifest.json'}:
            raise ValueError('Manifest mismatch')
        payload = {n:z.read(n) for n in names}
        for n,h in record['files'].items():
            if hashlib.sha256(payload[n]).hexdigest() != h:
                raise ValueError('File hash mismatch')
        return record,payload,digest


def verify(path):
    return read_package(path)[0]

def main():
    import argparse
    from .runtime_lock import exclusive
    p=argparse.ArgumentParser(); p.add_argument('project',type=int); p.add_argument('destination'); p.add_argument('files',nargs='+'); p.add_argument('--confirm-offline',action='store_true'); a=p.parse_args()
    if not a.confirm_offline: p.error('Stop all writers and confirm offline')
    with exclusive():
        from . import main as api
        from .db import SessionLocal
        from .models import Project
        with SessionLocal() as db:
            project=db.get(Project,a.project)
            if not project: p.error('Unknown project')
            print(export(api._project_workspace(project),a.destination,a.files))
if __name__=='__main__': main()

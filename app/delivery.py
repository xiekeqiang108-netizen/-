"""Offline delivery: operator must stop UDF and other project writers first."""
import argparse
import json
import os
import subprocess
import uuid
import re
import stat
from pathlib import Path
from .quality import manifest, digest


from .git_workspace import clean, git

def deliver(root, stage, patch, expected, journal):
    root,stage=Path(root),Path(stage)
    if any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in stage.rglob("*")): raise ValueError("Linked stage")
    before=clean(root)
    source=manifest(root); target=manifest(stage)
    if digest([source,target,patch,before])!=expected: raise ValueError('Approval fingerprint mismatch')
    changed=sorted(k for k in target if source.get(k)!=target[k])
    added=sorted(set(target)-set(source))
    if not changed or set(source)-set(target): raise ValueError('Deletion and rename are not supported')
    from .quality import protected
    for k in changed:
        if protected(k) or Path(k).suffix.lower() not in {'.py','.js','.ts','.html','.css','.md','.json'}: raise ValueError('Protected or unsupported file')
        for part in k.split('/'):
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',part) or part.endswith('.') or part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}: raise ValueError('Unsafe portable path')
        if k not in added: git(root,'ls-files','--error-unmatch','--',k)
    if len({k.casefold() for k in target})!=len(target): raise ValueError('Case collision')
    for k in added:
        if any(parent.exists() and not parent.is_dir() for parent in (root/k).parents): raise ValueError("Parent is not a directory")
        if (root/k).exists(): raise ValueError('Destination already exists')
        check=subprocess.run(['git','-C',str(root),'check-ignore','--no-index','--',k],capture_output=True)
        if check.returncode!=1: raise ValueError('Ignored or invalid destination')
    for k in changed:
        p=stage/k
        if p.is_symlink() or not stat.S_ISREG(p.stat().st_mode): raise ValueError('Unsafe staged file')
    journal=Path(journal); journal.mkdir(parents=True,exist_ok=False)
    record={'before':before,'after':None,'state':'prepared','files':changed,'added':added,'fingerprint':expected}
    def save():
        temp=journal/'record.tmp'; temp.write_text(json.dumps(record,indent=2),encoding='utf-8'); os.replace(temp,journal/'record.json')
    save()
    originals={k:(root/k).read_bytes() for k in changed if k not in added}
    created=[]; directories=[]
    for i,k in enumerate(changed):
        if k in originals: (journal/f'{i}.original').write_bytes(originals[k])
    try:
        for k in changed:
            data=(stage/k).read_bytes()
            import hashlib
            if hashlib.sha256(data).hexdigest()!=target[k]: raise ValueError('Stage changed')
            dest=root/k
            if k in added:
                missing=[]; parent=dest.parent
                while not parent.exists(): missing.append(parent); parent=parent.parent
                for directory in reversed(missing): directory.mkdir(); directories.append(directory)
                with dest.open('xb') as f:
                    created.append(dest); f.write(data)
            else: dest.write_bytes(data)
        if manifest(root)!=target: raise ValueError('Delivered content mismatch')
        git(root,'add','--',*changed)
        git(root,'commit','-m','UDF approved delivery')
        record.update(after=git(root,'rev-parse','HEAD'),state='delivered'); save()
    except Exception:
        for dest in reversed(created): dest.unlink()
        for directory in reversed(directories): directory.rmdir()
        for k,data in originals.items(): (root/k).write_bytes(data)
        git(root,'reset','--mixed',before)
        record['state']='restored'; save(); raise
    return record


def _main():
    from . import main as api
    from .db import SessionLocal
    from .models import Project
    from .v20_models import ExecutionProposal
    from .services import create_backup
    p=argparse.ArgumentParser(); p.add_argument('project',type=int); p.add_argument('proposal',type=int); p.add_argument('--approve'); p.add_argument('--confirm-offline',action='store_true'); a=p.parse_args()
    if not a.confirm_offline: p.error('Stop UDF and all project writers; confirm offline')
    with SessionLocal() as db:
        proposal=db.get(ExecutionProposal,a.proposal)
        if not proposal or proposal.project_id!=a.project or proposal.status!='approved_for_manual_merge': raise SystemExit('Approved proposal required')
        root=api._project_workspace(db.get(Project,a.project)); stage=api._latest_staged_workspace(a.project,a.proposal)
        if not api.quality_report(a.project,a.proposal,db)['eligible']: raise SystemExit('Quality gate blocked')
        token=digest([manifest(root),manifest(stage),proposal.patch_text,clean(root)])
        if not a.approve:
            print('Review staged diff before approval. Fingerprint:',token); return
        if a.approve!=token: raise SystemExit('Fingerprint mismatch')
        patch=proposal.patch_text
    from . import delivery_recovery as recovery
    recovery.ready(api.ROOT)
    backup=create_backup()
    journal=recovery.safe_path(api.ROOT/'deliveries'/f'{a.project}-{a.proposal}-{uuid.uuid4().hex}')
    rec=recovery.start(api.ROOT,a.project,a.proposal,digest(manifest(stage)),fingerprint=token)
    if rec['patch'] != digest(patch) or digest([manifest(root),manifest(stage),patch,rec['head']]) != token:
        raise SystemExit('Approval changed')
    result=deliver(root,stage,patch,token,journal)
    expected=recovery.view(api.ROOT,rec)
    recovery.require(expected['step']=='commit_metadata' and expected['head']==result['after'],'Unexpected delivery result')
    recovery.finish(api.ROOT,rec,expected,dict(journal=str(journal),backup=backup.name,**result))
    print(json.dumps(dict(result,checkpoint=rec['id']),indent=2))

def main():
    from .runtime_lock import exclusive
    with exclusive():
        return _main()

if __name__=='__main__': main()

"""Read-only bounded static Python import impact preview; not test evidence."""
import ast
import hashlib
import os
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from .db import get_db
from .models import Project
from .v20_models import ExecutionProposal
from .quality import IGNORE, digest, protected
from .path_guard import linked

router = APIRouter(prefix='/api/v83/projects/{pid}')


def module_name(path):
    parts = path.removesuffix('.py').split('/')
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


def analyze(root, changed):
    root = Path(root)
    if linked(root):
        raise ValueError('Linked workspace')
    sources, trees, warnings = {}, {}, []
    total = 0
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            if linked(Path(base)/name):
                raise ValueError('Linked path')
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and not d.startswith('.'))
        for name in sorted(files):
            p = Path(base)/name
            if p.suffix != '.py' or name.startswith('.'):
                continue
            if not p.is_file() or len(sources) >= 200 or p.stat().st_size > 128000:
                raise ValueError('Python index limit or invalid file')
            with p.open('rb') as f:
                raw = f.read(128001)
            total += len(raw)
            if len(raw)>128000 or total>8_000_000:
                raise ValueError('Python index byte limit')
            rel = p.relative_to(root).as_posix()
            sources[rel] = hashlib.sha256(raw).hexdigest()
            try:
                trees[rel] = ast.parse(raw)
            except (SyntaxError, ValueError, UnicodeError):
                warnings.append(rel)
    changed = sorted(set(changed))
    modules = {}
    for p in sorted(set(sources)|{p for p in changed if p.endswith('.py')}):
        m = module_name(p)
        if m:
            modules.setdefault(m,set()).add(p)
    reverse = {}
    for path, tree in trees.items():
        package = module_name(path).split('.') if path.endswith('/__init__.py') else module_name(path).split('.')[:-1]
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    if node.level > len(package):
                        continue
                    prefix = package[:len(package)-node.level+1]
                    base = '.'.join(prefix+([node.module] if node.module else []))
                else:
                    base = node.module or ''
                names = [base] + [f'{base}.{a.name}' for a in node.names]
            for name in names:
                parts = name.split('.')
                for i in range(1,len(parts)+1):
                    for target in modules.get('.'.join(parts[:i]),()):
                        if target != path:
                            reverse.setdefault(target,set()).add(path)
    affected = set(changed)
    pending = list(changed)
    while pending:
        for p in reverse.get(pending.pop(),()):
            if p not in affected:
                affected.add(p); pending.append(p)
    return {'changed':changed,'affected':sorted(affected-set(changed)),
            'suggested_tests':sorted(p for p in affected if p.endswith('.py') and protected(p)),
            'parse_errors':sorted(warnings),'indexed_files':len(sources),
            'python_snapshot':digest(sources),'full_regression_required':True,
            'test_evidence':False,'limitations':['static imports only','source tree only','no runtime or dynamic dependency guarantee']}


@router.get('/proposals/{proposal_id}/impact')
def preview(pid:int, proposal_id:int, db:Session=Depends(get_db)):
    from .workspace_access import _project_workspace, _validate_patch_paths
    p=db.get(Project,pid); proposal=db.get(ExecutionProposal,proposal_id)
    if not p or not proposal or proposal.project_id!=pid:
        raise HTTPException(404,'Project or proposal missing')
    paths=_validate_patch_paths(proposal.patch_text)
    try:
        result=analyze(_project_workspace(p),paths)
    except (ValueError,OSError,RecursionError):
        raise HTTPException(409,'Impact index unavailable')
    result['fingerprint']=digest([pid,proposal_id,proposal.patch_text,result['python_snapshot']])
    return result

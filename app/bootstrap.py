"""Initialize a managed blank project with a trusted Python starter, offline."""
from pathlib import Path
from .delivery import git, clean
from .quality import manifest

STARTER={'app.py':'def main():\n    return "ready"\n\nif __name__ == "__main__":\n    print(main())\n', 'tests/test_smoke.py':'from app import main\n\ndef test_main():\n    assert main() == "ready"\n', 'pytest.ini':'[pytest]\npythonpath = .\n'}

def initialize(root):
    root=Path(root)
    if root.is_symlink() or getattr(root,'is_junction',lambda:False)() or not root.is_dir(): raise ValueError('Invalid project directory')
    if set(p.name for p in root.iterdir())-{'README.md','project_config.json'}: raise ValueError('Only fresh managed projects supported')
    if any(p.is_symlink() or not p.is_file() for p in root.iterdir()): raise ValueError('Unsafe project directory')
    manifest(root)  # Reject unsafe existing files before writing or staging.
    created=[]
    try:
        for name,body in STARTER.items():
            p=root/name
            p.parent.mkdir(exist_ok=True)
            with p.open('x',encoding='utf-8') as f:
                created.append(p); f.write(body)
        git(root,'init'); git(root,'config','user.name','UDF Local'); git(root,'config','user.email','udf@localhost'); git(root,'add','--','.')
        git(root,'commit','-m','UDF trusted Python starter')
        return {'commit':clean(root),'files':sorted(manifest(root))}
    except Exception:
        # Preserve partial repository for operator inspection; never delete existing data.
        raise

def _main():
    import argparse
    from . import main as api
    from .db import SessionLocal
    from .models import Project
    p=argparse.ArgumentParser(); p.add_argument('project',type=int); p.add_argument('--confirm-offline',action='store_true'); a=p.parse_args()
    if not a.confirm_offline: p.error('Stop UDF and other writers first; confirm offline')
    with SessionLocal() as db:
        project=db.get(Project,a.project)
        if not project: p.error('Project missing')
        root=api._project_workspace(project)
        print(initialize(root))
def main():
    from .runtime_lock import exclusive
    with exclusive():
        return _main()

if __name__=='__main__': main()

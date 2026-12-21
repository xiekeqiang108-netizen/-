import hashlib
from pathlib import Path
from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .path_guard import linked, read_single_file, directory_id

class QualityEvidence(Base):
    __tablename__ = 'quality_evidence'
    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey('execution_proposals.id'), index=True)
    test_id: Mapped[int] = mapped_column(ForeignKey('test_runs.id'), unique=True)
    fingerprint: Mapped[str] = mapped_column(Text)
    source_fingerprint: Mapped[str] = mapped_column(Text)
    patch_fingerprint: Mapped[str] = mapped_column(Text)

IGNORE = {'.git','__pycache__','.venv','venv','node_modules','.pytest_cache'}
def manifest(root):
    if linked(root): raise ValueError("Linked root")
    result = {}

    def visit(folder):
        identity = directory_id(folder)
        for p in sorted(folder.iterdir()):
            if linked(p): raise ValueError("Linked path")
            if p.name in IGNORE: continue
            if p.is_dir():
                visit(p)
            else:
                result[p.relative_to(root).as_posix()] = hashlib.sha256(read_single_file(p)).hexdigest()

        if directory_id(folder) != identity:
            raise ValueError("Workspace directory replaced")
    visit(root)
    return result

def digest(value):
    import json
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()

def protected(path):
    p = Path(path.lower())
    return any(x in {'tests','test','testing'} for x in p.parts) or p.name.startswith('test_') or p.name.endswith('_test.py') or p.name in {'conftest.py','pytest.ini','pyproject.toml','setup.cfg','tox.ini','setup.py','requirements.txt','requirements-dev.txt','dockerfile'}

def findings(source, staged):
    return sorted(p for p in source if protected(p) and source[p] != staged.get(p)) + sorted(p for p in staged if p not in source and protected(p))

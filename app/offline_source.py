"""Only use stopped, checkpointed SQLite files. SQLite opens a private copy."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from .path_guard import linked


def inspect(source):
    p = Path(source).absolute()
    if any(linked(x) for x in (p, *p.parents)):
        raise ValueError('Linked path denied')
    if not p.is_file() or p.stat().st_nlink != 1 or not p.stat().st_size:
        raise ValueError('Expected a nonempty independent database')
    for suffix in ('-wal', '-shm', '-journal'):
        item = Path(str(p)+suffix)
        if linked(item) or item.exists():
            raise ValueError('Database sidecars present; stop writers first')
    with p.open('rb') as f:
        return p, hashlib.file_digest(f,'sha256').hexdigest()


@contextmanager
def isolated(source):
    p, original = inspect(source)
    with TemporaryDirectory(prefix='udf-offline-') as temp:
        copy = Path(temp)/'source.db'
        shutil.copyfile(p, copy)
        if inspect(copy)[1] != original:
            raise ValueError('Snapshot mismatch')
        try:
            yield copy, original
        finally:
            if inspect(p)[1] != original:
                raise ValueError('Source changed during rehearsal')

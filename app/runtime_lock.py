"""Cooperative, nonblocking exclusive runtime lock. Never unlink the lock file."""
import os
from contextlib import contextmanager
from pathlib import Path

class RuntimeBusy(RuntimeError):
    pass

@contextmanager
def exclusive(root=None):
    if root is None:
        from .db import ROOT
        root=ROOT
    path=Path(root)/'.udf-runtime.lock'
    if path.is_symlink() or getattr(path,'is_junction',lambda:False)():
        raise RuntimeBusy('Unsafe runtime lock path')
    with path.open('a+b') as f:
        if os.fstat(f.fileno()).st_size==0:
            f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeBusy('Runtime locked; stop UDF and other managed writers') from exc
        try:
            yield
        finally:
            f.seek(0)
            if os.name=='nt': msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(f.fileno(),fcntl.LOCK_UN)

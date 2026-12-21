"""Reject linked managed paths and pre-existing new workspaces."""
import re
from pathlib import Path


def linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def project_path(root, slug, fresh=False):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{1,159}', slug) or slug.upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        raise ValueError('Invalid workspace name')
    parent = Path(root) / 'projects'
    path = parent / slug
    if linked(parent) or linked(path):
        raise ValueError('Linked workspace denied')
    if fresh and path.exists():
        raise ValueError('Workspace already exists')
    return path


def read_single_file(path, limit=-1):
    """Read only a stable, single-link regular file. Recheck before release."""
    import os
    import stat

    def check(info):
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('Unsafe workspace file')
        fields = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        # Windows 上新写入文件的 lstat/fstat ctime 精度可能不同，不能据此判定被替换。
        return fields if os.name == 'nt' else fields + (info.st_ctime_ns,)

    expected = check(path.lstat())
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        if check(os.fstat(stream.fileno())) != expected:
            raise ValueError('Workspace file replaced')
        data = stream.read(limit)
        if check(os.fstat(stream.fileno())) != expected or check(path.lstat()) != expected:
            raise ValueError('Workspace file changed')
    return data


def directory_id(path):
    import stat
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Unsafe workspace directory')
    return info.st_dev, info.st_ino

"""Git operations shared by delivery, snapshots and recovery."""

import os
import subprocess
from pathlib import Path


def git(root, *args, input=None):
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.eol=lf",
            "-C",
            str(root),
            *args,
        ],
        input=input,
        text=True,
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def clean(root):
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise ValueError("Project must be its own Git repository")
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Git working tree must be clean")
    if any(
        p.is_symlink() or getattr(p, "is_junction", lambda: False)()
        for p in root.rglob("*")
    ):
        raise ValueError("Links are not supported")
    return git(root, "rev-parse", "HEAD")

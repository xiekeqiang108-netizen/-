"""Shared fixed Docker runner command and targeted cleanup."""
import re
import subprocess
from pathlib import Path

def docker_test_command(workspace: Path, image: str):
    from uuid import uuid4
    # Fixed argv only: no user-provided shell command, no network, no host project mount.
    return [
        "docker", "run", "--rm", "--name", "udf-test-" + uuid4().hex, "--network", "none", "--log-driver", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", "512m", "--cpus", "1.0", "--pids-limit", "128",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m,mode=1777",
        "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTEST_ADDOPTS=-p no:cacheprovider",
        "-v", f"{workspace}:/workspace:ro", "-w", "/workspace",
        "--entrypoint", "python", image, "-m", "pytest", "-q", "-p", "no:cacheprovider"
    ]

def cleanup_test_container(command):
    # Only remove the unique container created by this invocation, never prune.
    if command[:3] != ["docker", "run", "--rm"] or "--name" not in command:
        return "cleanup unconfirmed (no Docker container identity)"
    name = command[command.index("--name") + 1]
    if not re.fullmatch(r"udf-test-[0-9a-f]{32}", name):
        return "cleanup unconfirmed (invalid container identity)"
    try:
        result = subprocess.run(["docker", "rm", "-f", name], capture_output=True,
                                text=True, timeout=10, shell=False)
        if result.returncode == 0:
            return "cleanup succeeded for " + name
    except Exception:
        pass
    return "cleanup unconfirmed for " + name



class RunnerOutputLimit(RuntimeError):
    """A candidate exceeded the combined output budget; never a passing run."""


def run_bounded(command, *, cwd, timeout, capture_output=True, text=True, shell=False, env=None):
    """Drain combined output in bounded chunks, keeping only a diagnostic tail.

    Kill the CLI on overflow or timeout; the caller must separately clean up the
    named Docker container. Never treat an incomplete drain as success.
    """
    import threading
    import hashlib
    if shell or not capture_output or not text:
        raise ValueError('Fixed runner requires captured text and shell=False')
    limit = 1024 * 1024
    tail_limit = 12000
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            shell=False, bufsize=0, env=env)
    tail = bytearray()
    overflow = threading.Event()
    errors = []
    full_hash = hashlib.sha256()
    full_bytes = 0
    def drain():
        nonlocal full_bytes
        total = 0
        try:
            with proc.stdout as stream:
                while True:
                    chunk = stream.read(8192)
                    if not chunk:
                        break
                    total += len(chunk)
                    full_hash.update(chunk)
                    full_bytes = total
                    tail.extend(chunk)
                    if len(tail) > tail_limit:
                        del tail[:-tail_limit]
                    if total > limit:
                        overflow.set()
                        proc.kill()
                        break
        except Exception as exc:
            errors.append(exc)
            try:
                proc.kill()
            except OSError:
                pass
    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = False
    try:
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            proc.wait(timeout=5)
    finally:
        reader.join(timeout=2)
    if reader.is_alive():
        raise RuntimeError('Runner output drain incomplete')
    output = tail.decode('utf-8', errors='replace')
    if overflow.is_set():
        raise RunnerOutputLimit('Combined runner output exceeded 1 MiB')
    if timed_out:
        raise subprocess.TimeoutExpired(command, timeout, output=output)
    if errors:
        raise RuntimeError('Runner output read failed') from errors[0]
    result = subprocess.CompletedProcess(command, proc.returncode, output, '')
    result.full_output = {'sha256': full_hash.hexdigest(), 'bytes': full_bytes}
    return result

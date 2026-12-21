"""Offline environment inspection and fail-closed pre-start SQLite snapshot.
No application imports, candidate execution, network probes or secret values.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sqlite3
import sys
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[1]


def runtime_root():
    return Path(os.environ.get('UDF_RUNTIME_ROOT', str(SOURCE))).absolute()


def safe_path(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise ValueError('Unsafe runtime path (link or junction)')
    return path


def dependency_report(requirements):
    from packaging.requirements import Requirement
    rows = []
    for line in requirements.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        req = Requirement(line)
        if req.marker and not req.marker.evaluate():
            continue
        try:
            version = metadata.version(req.name)
            status = 'ok' if req.specifier.contains(version, prereleases=True) else 'version_mismatch'
        except metadata.PackageNotFoundError:
            version, status = None, 'missing'
        rows.append(dict(name=req.name, required=str(req.specifier), installed=version, status=status))
    return rows


def port_available():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(('127.0.0.1', 8000))
        return True
    except OSError:
        return False


def database_state(root):
    path = safe_path(root / 'data' / 'udf.db')
    if path.parent.exists() and not path.parent.is_dir():
        return 'invalid'
    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = safe_path(Path(str(path) + suffix))
        if sidecar.exists():
            return 'sidecars_present'
    if not path.exists():
        return 'new'
    if path.is_file() and path.stat().st_nlink != 1:
        return 'hardlinked'
    if not path.is_file() or path.stat().st_size == 0:
        return 'invalid'
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True, timeout=3)) as db:
            if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                return 'invalid'
            return 'foreign_key_error' if db.execute('PRAGMA foreign_key_check').fetchone() else 'ok'
    except sqlite3.Error:
        return 'invalid'


def inspect_environment(root, source=SOURCE):
    root = safe_path(root)
    try:
        deps = dependency_report(source/'requirements.txt')
        dep_status = 'ok' if all(row['status']=='ok' for row in deps) else 'failed'
    except (ImportError, OSError, ValueError):
        deps, dep_status = [], 'unavailable'
    metrics = None
    try:
        import psutil
        metrics = {'memory_total_bytes': psutil.virtual_memory().total,
                   'memory_available_bytes': psutil.virtual_memory().available,
                   'cpu_logical': psutil.cpu_count()}
    except (ImportError, OSError):
        pass
    state = database_state(root)
    free = shutil.disk_usage(root).free
    checks = {'python': platform.python_version(), 'python_target': sys.version_info[:2] == (3,12),
              'platform': platform.system(), 'dependencies': deps, 'dependency_status': dep_status,
              'tools': {name: bool(shutil.which(name)) for name in ('git','docker','ollama','nvidia-smi')},
              'database': state, 'port_8000_available': port_available(), 'free_disk_bytes': free,
              'resources': metrics, 'owner_password_configured': len(os.getenv('UDF_OWNER_TOKEN','')) >= (1 if os.getenv('UDF_ALLOW_WEAK_OWNER_PASSWORD') == '1' else 32),
              'openai_key_configured': bool(os.getenv('OPENAI_API_KEY')),
              'scheduler_enabled': os.getenv('UDF_ENABLE_SCHEDULER') == '1',
              'local_model_enabled': os.getenv('UDF_R06C_ENABLE') == '1',
              'docker_runner_enabled': os.getenv('UDF_ENABLE_R07_LOCAL_RUNNER') == '1'}
    blockers = []
    if not checks['python_target']: blockers.append('python_3_12_required')
    if dep_status != 'ok': blockers.append('dependencies_not_ready')
    if state not in ('new','ok'): blockers.append('database_requires_offline_review')
    if not checks['port_8000_available']: blockers.append('port_8000_busy')
    if free < 1024**3: blockers.append('disk_below_1_gib')
    warnings = [name+'_not_found' for name, present in checks['tools'].items() if not present]
    if not checks['owner_password_configured']: warnings.append('owner_password_required_at_start')
    if metrics and metrics['memory_available_bytes'] < 6*1024**3: warnings.append('office_memory_below_6_gib')
    return {'checks': checks, 'blockers': blockers, 'warnings': warnings,
            'preflight_ok': not blockers, 'production_ready': False,
            'not_verified': ['real_model','docker_execution','browser_login','windows_workflow','historical_upgrade','long_run']}


def backup_before_start(root):
    """Call only under the managed runtime lock, before importing app.main."""
    root = safe_path(root)
    state = database_state(root)
    if state == 'new':
        return None
    if state != 'ok':
        raise RuntimeError('Database requires offline review; no startup performed')
    source = root/'data'/'udf.db'
    with source.open('rb') as f:
        original = hashlib.file_digest(f, 'sha256').hexdigest()
    backups = safe_path(root/'backups')
    backups.mkdir(exist_ok=True)
    if shutil.disk_usage(backups).free < source.stat().st_size + 1024**3:
        raise RuntimeError('Insufficient space for startup database snapshot')
    directory = Path(tempfile.mkdtemp(prefix='prestart-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-', dir=backups))
    snapshot = directory/'udf.db'
    deadline = time.monotonic()+60
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('Database snapshot timeout')
    try:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1', uri=True, timeout=3)) as src, closing(sqlite3.connect(snapshot, timeout=3)) as dst:
            src.backup(dst, pages=128, progress=progress, sleep=.05)
            if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise RuntimeError('Snapshot integrity check failed')
            if dst.execute('PRAGMA foreign_key_check').fetchone():
                raise RuntimeError('Snapshot foreign key check failed')
        with source.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != original or database_state(root) != 'ok':
                raise RuntimeError('Database changed during snapshot')
        with snapshot.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        manifest = {'sha256': digest, 'source_sha256': original, 'bytes': snapshot.stat().st_size, 'state': 'verified_snapshot',
                    'production_ready': False, 'created_utc': datetime.now(timezone.utc).isoformat()}
        with (directory/'manifest.json').open('x', encoding='utf-8') as stream:
            json.dump(manifest, stream, indent=2)
            stream.flush(); os.fsync(stream.fileno())
        return directory
    except Exception:
        # Preserve incomplete evidence; never label a partial snapshot verified.
        (directory/'INCOMPLETE.txt').write_text('Startup blocked; inspect this incomplete backup offline.\n', encoding='utf-8')
        raise


def install_dependencies(root, source=SOURCE):
    """Explicit installer; keep managed runtime locked during pip changes."""
    from .runtime_lock import exclusive
    if sys.version_info[:2] != (3,12):
        raise RuntimeError('Python 3.12 required')
    with exclusive(safe_path(root)):
        if not port_available():
            raise RuntimeError('Stop running UDF before installing dependencies')
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', str(source/'requirements.txt')], cwd=source, check=True)
        subprocess.run([sys.executable, '-m', 'pip', 'check'], cwd=source, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install', action='store_true', help='Explicitly install declared dependencies while holding runtime lock')
    parser.add_argument('--strict', action='store_true', help='Exit nonzero if preflight blockers exist')
    parser.add_argument('--output', type=Path, help='New report file; never overwrite')
    args = parser.parse_args()
    try:
        if args.install:
            install_dependencies(runtime_root())
        report = inspect_environment(runtime_root())
        text = json.dumps(report, indent=2, ensure_ascii=True)
        if args.output:
            with args.output.open('x', encoding='utf-8') as f:
                f.write(text+'\n')
        print(text)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print('Preflight failed: '+type(exc).__name__, file=sys.stderr)
        return 2
    return int(args.strict and not report['preflight_ok'])


if __name__=='__main__':
    sys.exit(main())

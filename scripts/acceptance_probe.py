"""Explicit, offline-first environment acceptance; never approves production."""
import argparse
from contextlib import closing
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
from urllib.parse import urlsplit
import http.client


def command(args, timeout=8):
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def database(path):
    if not path.is_file():
        return 'missing'
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
            return 'ok' if db.execute('PRAGMA quick_check').fetchall()==[('ok',)] else 'failed'
    except sqlite3.Error:
        return 'failed'


def model_probe(url):
    # No redirects, proxies, credentials, model prompts or remote endpoints.
    try:
        u = urlsplit(url)
        if (u.scheme != 'http' or u.hostname not in ('127.0.0.1', '::1') or
            u.username or u.password or u.query or u.fragment or u.path not in ('/v1', '/v1/')):
            return 'rejected'
        with closing(http.client.HTTPConnection(u.hostname, u.port or 80, timeout=5)) as conn:
            conn.request('GET', '/v1/models')
            response = conn.getresponse()
            if response.status != 200:
                return 'failed'
            body = json.loads(response.read(1024*1024+1))
            return 'ok' if isinstance(body, dict) and isinstance(body.get('data'), list) and body['data'] else 'failed'
    except (ValueError, OSError, http.client.HTTPException, UnicodeError):
        return 'failed'


def inspect(root, model_url=None, docker=False):
    checks = {'windows': platform.system() == 'Windows', 'python': platform.python_version(),
              'python_target': sys.version_info[:2] == (3,12), 'git': command(['git','--version']),
              'docker_cli': bool(shutil.which('docker')), 'docker_engine': 'not_requested',
              'local_model_catalog': 'not_requested', 'database': database(root/'data'/'udf.db'),
              'free_disk_bytes': shutil.disk_usage(root).free}
    deps = {}
    for name in ('fastapi','uvicorn','sqlalchemy','pydantic','httpx','pytest','psutil','openpyxl','ruff'):
        try: deps[name] = metadata.version(name)
        except metadata.PackageNotFoundError: deps[name] = 'missing'
    checks['dependencies'] = deps
    try:
        import psutil
        checks['resources'] = {'cpu_percent': psutil.cpu_percent(interval=.2),
                               'memory_available_bytes': psutil.virtual_memory().available}
    except Exception:
        checks['resources'] = None
    checks['gpu_query'] = 'ok' if shutil.which('nvidia-smi') and command(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits']) else 'unavailable'
    if docker:
        checks['docker_engine'] = 'ok' if command(['docker','info','--format','{{.ServerVersion}}']) else 'failed'
    if model_url:
        checks['local_model_catalog'] = model_probe(model_url)
    return {'checks': checks, 'production_ready': False,
            'pending': ['windows_workflow','model_generation','docker_isolated_execution','scheduler_lifecycle','browser','historical_database_upgrade','long_run','security_review']}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--model-url')
    p.add_argument('--docker',action='store_true')
    p.add_argument('--tests',action='store_true')
    a=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    runtime=Path(os.environ.get('UDF_RUNTIME_ROOT',str(root))).resolve()
    if not runtime.is_dir(): p.error('Runtime directory missing')
    out=a.output.resolve(); out.mkdir(parents=True,exist_ok=False)
    report=inspect(runtime,a.model_url,a.docker)
    report['release']=(root/'VERSION').read_text().strip()
    report['regression']='not_requested'
    def save():
        tmp=out/'report.tmp'; tmp.write_text(json.dumps(report,indent=2),encoding='utf-8'); tmp.replace(out/'report.json')
    save()
    if a.tests:
        from test_supervisor import execute
        report['regression']='running'; save()
        result=execute(root,out/'tests')
        report['regression']={k:result[k] for k in ('status','collected','passed','skipped')}; save()
        if result['status']!='passed': return 1
    print('Report:',out/'report.json')
    return 0

if __name__=='__main__': sys.exit(main())

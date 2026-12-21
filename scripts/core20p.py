"""Offline acceptance on the exact bundled demo, never an imported project."""
import hashlib
import io
import json
import platform
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

EXPECTED='87bf9137743b192c842ec29ac6d75def72a4226dec02a8dcf6103f84cc0ee414'


def exercise(raw):
    if hashlib.sha256(raw).hexdigest()!=EXPECTED:
        raise ValueError('Sample checksum mismatch')
    with tempfile.TemporaryDirectory(prefix='udf-demo-') as folder:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            z.extractall(folder)
        def run(args,data=b''):
            return subprocess.run([sys.executable,'-I','-S','-B',*args],cwd=folder,
                                  timeout=25,capture_output=True,input=data)
        tests=run(['-c',"import sys,unittest;sys.path.insert(0,'.');unittest.main(module=None,argv=['test','discover','-s','tests'])"])
        cli=run(['main.py'],'猫\r\n狗\n猫\n\n'.encode())
        return dict(unit_tests=tests.returncode==0 and b'Ran 5 tests' in tests.stderr,
                    utf8_cli=cli.returncode==0 and cli.stdout=='猫\n狗\n'.encode())


def main():
    root=Path(__file__).resolve().parents[1]
    report=dict(system=platform.system(),python=platform.python_version(),production_ready=False,
                build=json.loads((root/'BUILD_INFO.json').read_text(encoding='utf8'))['build'])
    checks=dict(python312_x64=sys.version_info[:2]==(3,12) and sys.maxsize>2**32)
    step='dependencies'
    try:
        import importlib
        for name in ('fastapi','sqlalchemy','pydantic','httpx','uvicorn','openpyxl','tree_sitter',
                     'tree_sitter_python','tree_sitter_javascript','tree_sitter_typescript','psutil'):
            step=name
            importlib.import_module(name)
        step='pip_check'
        checks[step]=subprocess.run([sys.executable,'-I','-m','pip','check'],capture_output=True,timeout=60).returncode==0
        step='sample'
        checks.update(exercise((root/'examples/LineUnique20O.zip').read_bytes()))
    except Exception as exc:
        report.update(failed_step=step,error=type(exc).__name__)
        checks[step]=False
    report.update(checks=checks,offline_verified=all(checks.values()))
    path=Path(tempfile.mkdtemp(prefix='udf-core-'))/'summary.json'
    path.write_text(json.dumps(report,indent=2),encoding='utf8')
    print(path.read_text(encoding='utf8'))
    print('Report:',path)
    return 0 if report['offline_verified'] else 1


if __name__=='__main__':
    sys.exit(main())

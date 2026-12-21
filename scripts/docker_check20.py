"""Probe a local, already built sandbox image with disposable tests only."""
import json
import re
import subprocess
import tempfile
from pathlib import Path
from app.docker_runner import docker_test_command, run_bounded, cleanup_test_container

PROBE = """import os, socket, pathlib
def test_isolation():
    assert os.geteuid()!=0
    assert all(name=='lo' for _,name in socket.if_nameindex())
    mounts=pathlib.Path('/proc/mounts').read_text().splitlines()
    for name in ['/', '/workspace']:
        assert any(r.split()[1]==name and 'ro' in r.split()[3].split(',') for r in mounts)
    assert 'NoNewPrivs:\\t1' in pathlib.Path('/proc/self/status').read_text()
    print('UDF_ISOLATED',flush=True)
"""


def docker(*args):
    return subprocess.run(['docker',*args],capture_output=True,text=True,timeout=15,check=True).stdout.strip()


def gone(name):
    return not docker('ps','-a','--filter','name=^/'+name+'$','--format','{{.Names}}')


def probe(root,image):
    results=[]
    for timeout_case in (False,True):
        code=PROBE+('    import time; time.sleep(60)\n' if timeout_case else '')
        (root/'test_isolation.py').write_text(code,encoding='utf-8')
        cmd=docker_test_command(root,image)+['-s']
        cmd.insert(3,'--pull=never')
        name=cmd[cmd.index('--name')+1]
        ok=False
        try:
            r=run_bounded(cmd,cwd=root,timeout=10 if timeout_case else 45)
            ok=not timeout_case and r.returncode==0 and 'UDF_ISOLATED' in r.stdout
        except subprocess.TimeoutExpired as exc:
            ok=timeout_case and 'UDF_ISOLATED' in (exc.output or '')
        finally:
            if timeout_case or not ok:
                cleanup_test_container(cmd)
            removed=gone(name)
        results.append(dict(timeout_case=timeout_case,expected_result=ok,removed=removed))
        if not ok or not removed:
            break
    return dict(checks=results,verified=len(results)==2 and all(r['expected_result'] and r['removed'] for r in results))


def main():
    try:
        image=docker('image','inspect','--format','{{.Id}}','udf-python-sandbox:3.12')
        if not re.fullmatch('sha256:[0-9a-f]{64}',image):
            raise ValueError()
        with tempfile.TemporaryDirectory(prefix='udf-probe-') as folder:
            result=probe(Path(folder),image)
        print(json.dumps(dict(image=image,**result),indent=2))
        return 0 if result['verified'] else 1
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print('NOT VERIFIED - check Docker Desktop, Linux containers and local sandbox image.',type(exc).__name__)
        return 2


if __name__=='__main__':
    raise SystemExit(main())

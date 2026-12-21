"""Offline synthetic Windows job checks. No project code is launched."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile


def probe(run, root):
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR') if k in os.environ}
    env.update(TEMP=str(root), TMP=str(root))
    rows = []
    for expected, code, seconds in [
        ('passed', 'print("ready")', 10),
        ('timeout', 'import time;print("ready",flush=True);time.sleep(30)', 3),
        ('output_limit', 'print("x"*8192)', 10),
    ]:
        with tempfile.TemporaryFile(dir=root) as stream:
            status, rc, clean, residual = run(
                [sys.executable, '-I', '-S', '-c', code], root, env, stream, seconds,
                memory_limit=256*1024*1024, cpu_percent=50, output_limit=4096)
            stream.seek(0)
            output = stream.read(8192)
        ok = status == expected and clean and (
            len(output) > 4096 if expected == 'output_limit' else
            output.strip() == b'ready' and (rc == 0 if expected == 'passed' else residual))
        rows.append(dict(expected=expected, status=status, cleanup=clean, ok=ok))
        if not clean:
            break
    return dict(passed=len(rows)==3 and all(r['ok'] for r in rows), checks=rows)


def main():
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 12) or struct.calcsize('P') != 8:
        print('NOT VERIFIED - needs Windows and 64-bit Python 3.12')
        return 2
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from windows_job import run_windows
    with tempfile.TemporaryDirectory() as name:
        report = probe(run_windows, Path(name))
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Run trusted UDF tests in bounded, isolated subprocesses; retain evidence."""
from collections import Counter
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


def _live_group(pgid):
    """Linux: check live members of the session's original process group."""
    import psutil
    live = []
    for proc in psutil.process_iter(['status']):
        try:
            if os.getpgid(proc.pid) == pgid and proc.info['status'] != psutil.STATUS_ZOMBIE:
                live.append(proc.pid)
        except (ProcessLookupError, psutil.NoSuchProcess):
            continue
    return live


def _clean_group(proc):
    """Bounded cleanup. A detached/escaped session is not covered."""
    try:
        live = _live_group(proc.pid)
        if live:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    pass
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    proc.poll()
                    if not _live_group(proc.pid):
                        return True, True
                    time.sleep(.05)
        return not _live_group(proc.pid), bool(live)
    except (OSError, RuntimeError):
        return False, True


def run_process(command, root, log, timeout):
    env = os.environ.copy()
    # UDF does not require third-party pytest plugins. Avoid ambient instrumentation.
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env.pop('PYTEST_ADDOPTS', None)
    env.pop('PYTEST_PLUGINS', None)
    env['PYTHONUNBUFFERED'] = '1'
    start = time.monotonic()
    scratch = Path(tempfile.mkdtemp(prefix='udf-supervised-')).resolve()
    for key in ('TMPDIR', 'TEMP', 'TMP'):
        env[key] = str(scratch)
    linux = sys.platform.startswith('linux')
    proc = None
    status, code = 'launch_failed', None
    cleaned, had_live = False, False
    windows = sys.platform == 'win32'
    scope = ('linux_original_process_group' if linux else
             'windows_job_object' if windows else 'direct_child_only_unverified_tree')
    try:
        with log.open('wb') as stream:
            if windows:
                if __package__:
                    from .windows_job import run_windows
                else:
                    from windows_job import run_windows
                status, code, cleaned, had_live = run_windows(command, root, env, stream, timeout)
            else:
                try:
                    proc = subprocess.Popen(command, cwd=root, env=env, stdout=stream,
                                            stderr=subprocess.STDOUT, start_new_session=linux)
                    code = proc.wait(timeout=timeout)
                    status = 'passed' if code == 0 else 'failed'
                except subprocess.TimeoutExpired:
                    status = 'timeout'
                except KeyboardInterrupt:
                    status = 'interrupted'
                except OSError:
                    status = 'launch_failed'
                finally:
                    if proc is None:
                        cleaned = True
                    elif linux:
                        cleaned, had_live = _clean_group(proc)
                    else:
                        # No claim of process-tree cleanup on an unverified platform.
                        if proc.poll() is None:
                            proc.kill()
                        cleaned = proc.poll() is not None and status in ('passed', 'failed')
                    if proc is not None:
                        try:
                            proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            cleaned = False
    finally:
        if cleaned:
            try:
                shutil.rmtree(scratch)
            except OSError:
                cleaned = False
    if status == 'passed' and (not cleaned or had_live):
        status = 'cleanup_failed' if not cleaned else 'unexpected_live_group'
    return {'status': status, 'exit_code': code, 'seconds': round(time.monotonic()-start, 3),
            'log': log.name, 'cleanup_scope': scope, 'cleanup_confirmed': cleaned and (linux or windows),
            'live_group_detected': had_live, 'scratch_removed': not scratch.exists(),
            'retained_scratch': str(scratch) if scratch.exists() else None}


def evidence_matches(cases, nodes):
    """Check identity, not just count, against pytest collection node IDs."""
    expected = []
    for node in nodes:
        path, *parts = node.split('::', 1)
        if not parts or not path.endswith('.py'):
            return False
        # Parameter IDs may contain literal ::; preserve them.
        name = parts[0]
        prefix, bracket, param = name.partition('[')
        chain = prefix.split('::')
        classname = '.'.join([path[:-3].replace('/', '.'), *chain[:-1]])
        expected.append((classname, chain[-1] + bracket + param))
    actual = [(c.get('classname'), c.get('name')) for c in cases]
    return len(expected) == len(set(expected)) and Counter(actual) == Counter(expected)


def execute(root, output, timeout=90, batch_size=4):
    output.mkdir(parents=True, exist_ok=False)
    release_file = root / 'VERSION'
    if not release_file.is_file():
        release_file = Path(__file__).resolve().parents[1] / 'VERSION'
    report = {'status': 'running', 'release': release_file.read_text(encoding='utf-8').strip(),
              'discovery': None, 'batches': [], 'collected': 0, 'passed': 0, 'skipped': 0}
    def save():
        temp = output / 'report.tmp'
        temp.write_text(json.dumps(report, indent=2), encoding='utf-8')
        temp.replace(output / 'report.json')
    save()
    cmd = [sys.executable, '-m', 'pytest', '-q', '-o', 'faulthandler_timeout=20']
    report['discovery'] = run_process(cmd+['--collect-only', 'tests'], root, output/'collection.log', timeout)
    if report['discovery']['status'] != 'passed':
        report['status'] = 'failed'; save(); return report
    text = (output/'collection.log').read_text(encoding='utf-8', errors='replace')
    ids = []
    for line in text.splitlines():
        path, sep, node = line.strip().partition('::')
        path = path.replace('\\', '/')
        if sep and path.startswith('tests/'):
            ids.append(path + sep + node)
    count = re.search(r'(\d+) tests? collected', text)
    if not ids or len(ids) != len(set(ids)) or not count or int(count.group(1)) != len(ids):
        report['status'] = 'collection_mismatch'; save(); return report
    files = list(dict.fromkeys(node.split('::', 1)[0] for node in ids))
    report['collected'] = len(ids)
    for i in range(0, len(files), batch_size):
        group = files[i:i+batch_size]
        number = i//batch_size+1
        xml = output/f'batch-{number:02}.xml'
        expected = sum(node.split('::', 1)[0] in group for node in ids)
        record = run_process(cmd+[f'--junitxml={xml}', *group], root, output/f'batch-{number:02}.log', timeout)
        record.update(files=group, expected=expected, passed=0, skipped=0)
        if record['status'] == 'passed':
            try:
                cases = ET.parse(xml).findall('.//testcase')
                record['skipped'] = sum(case.find('skipped') is not None for case in cases)
                record['passed'] = sum(not any(case.find(tag) is not None for tag in ('failure','error','skipped')) for case in cases)
                if (len(cases) != expected or record['passed'] != expected or
                        not evidence_matches(cases, [node for node in ids if node.split('::', 1)[0] in group])):
                    record['status'] = 'incomplete'
            except (OSError, ET.ParseError):
                record['status'] = 'invalid_evidence'
        report['batches'].append(record)
        # A partial or mismatched XML report is diagnostic only, never verified success.
        record['verified_passed'] = record['passed'] if record['status'] == 'passed' else 0
        report['passed'] += record['verified_passed']
        report['skipped'] += record['skipped']
        save()
        print(f"Batch {number}: {record['status']} {record['passed']}/{expected}, exit={record['exit_code']}", flush=True)
    report['status'] = 'passed' if report['passed']==len(ids) and all(b['status']=='passed' for b in report['batches']) else 'failed'
    save(); return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--timeout', type=int, default=90)
    parser.add_argument('--batch-size', type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 600 or not 1 <= args.batch_size <= 30:
        parser.error('Invalid timeout or batch size')
    root = Path(__file__).resolve().parents[1]
    out = args.output.resolve() if args.output else Path(tempfile.mkdtemp(prefix='udf-test-report-'))/'run'
    print('Evidence:', out, flush=True)
    result = execute(root, out, args.timeout, args.batch_size)
    print(f"{result['status']}: {result['passed']}/{result['collected']}", flush=True)
    return 0 if result['status']=='passed' else 1

if __name__ == '__main__':
    sys.exit(main())

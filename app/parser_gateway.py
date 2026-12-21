"""Read-only parser gateway; subprocess isolation is not a security sandbox."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def analyze_archive(raw, parser='python-ast'):
    if parser != 'python-ast':
        raise ValueError('不支持的压缩包解析器')
    from .symbol_index import index_archive
    return index_archive(raw)


def worker_environment():
    # Explicit allowlist; do not forward API keys or Python startup settings.
    allowed = {'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL',
               'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'LOCALAPPDATA'}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def validate_result(data):
    if not isinstance(data, dict) or data.get('parser') != 'jedi':
        raise RuntimeError('解析协议无效')
    targets = data.get('targets')
    if not isinstance(targets, list) or len(targets) > 20:
        raise RuntimeError('解析目标超限')
    for target in targets:
        if not isinstance(target, dict):
            raise RuntimeError('解析目标无效')
        path = target.get('path')
        if (not isinstance(path, str) or not path or len(path) > 4096 or
                '\\' in path or ':' in path or path.startswith('/') or '..' in path.split('/') or
                not isinstance(target.get('name'), str) or len(target['name']) > 1024 or
                type(target.get('line')) is not int or target['line'] < 1):
            raise RuntimeError('解析目标无效')
    return {'schema_version': 1, 'parser': 'jedi', 'version': str(data.get('version', ''))[:64],
            'targets': [{k: t[k] for k in ('path', 'name', 'line')} for t in targets],
            'truncated': data.get('truncated') is True, 'runtime_resolution': False,
            'execution_allowed': False, 'requires_full_regression': True, 'sandboxed': False}


def run_windows_parser(command, request, cwd, timeout):
    from scripts.windows_job import run_windows
    payload = request.encode('utf-8')
    if len(payload) > 32768:
        raise ValueError('解析请求超限')
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
        source.write(payload)
        source.seek(0)
        status, code, clean, residual = run_windows(
            command, cwd, worker_environment(), output, timeout,
            stdin=source, memory_limit=512 * 1024 * 1024,
            cpu_percent=10, output_limit=65536)
        # residual is measured before termination, clean after termination.
        if not clean or (residual and status not in ('timeout', 'output_limit')):
            raise RuntimeError('解析进程清理异常')
        if status == 'output_limit':
            raise RuntimeError('解析结果超限')
        if status == 'timeout':
            raise TimeoutError('解析任务超时')
        if status != 'passed' or code != 0:
            raise RuntimeError('解析失败')
        output.seek(0)
        raw = output.read(65537)
        if len(raw) > 65536:
            raise RuntimeError('解析结果超限')
        return raw.decode('utf-8')


def locate_trusted(root, relative, line, column, *, trusted=False, timeout=10):
    if trusted is not True:
        raise PermissionError('仅允许明确授权的可信本地项目')
    if type(line) is not int or type(column) is not int or line < 1 or column < 0:
        raise ValueError('源码位置无效')
    if not 0 < timeout <= 30:
        raise ValueError('超时范围无效')
    root = Path(root).resolve(strict=True)
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix != '.py' or not path.is_file():
        raise ValueError('仅允许项目内 Python 文件')
    worker = Path(__file__).with_name('parser_worker.py')
    request = json.dumps([str(root), path.relative_to(root).as_posix(), line, column])
    if os.name == "nt":
        try:
            return validate_result(json.loads(run_windows_parser(
                [sys.executable, "-I", str(worker)], request, str(worker.parent), timeout)))
        except (ValueError, TypeError):
            raise RuntimeError("解析协议无效") from None
    try:
        result = subprocess.run([sys.executable, '-I', str(worker)], input=request,
                                capture_output=True, text=True, encoding='utf-8',
                                timeout=timeout, env=worker_environment(), cwd=str(worker.parent), check=False)
    except subprocess.TimeoutExpired:
        raise TimeoutError('解析任务超时') from None
    if result.returncode or len(result.stdout) > 65536:
        raise RuntimeError('解析失败或结果超限')
    try:
        return validate_result(json.loads(result.stdout))
    except (ValueError, TypeError):
        raise RuntimeError('解析协议无效') from None

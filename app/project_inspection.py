"""Bounded local ZIP inspection. No extraction, execution, installation or model calls."""
import ast
import hashlib
import io
import re
import stat
import threading
import tokenize
import unicodedata
import zipfile
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from .outbound_policy import PATTERNS

MAX_ARCHIVE = 25_000_000
MAX_TOTAL = 40_000_000
MAX_FILE = 2_000_000
MAX_ENTRIES = 2000
MAX_FINDINGS = 2000
MAX_PYTHON = 300
MAX_PY_BYTES = 8_000_000
SKIP_DIRS = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache', 'data', 'backups', 'dist', 'build'}
SECRET_NAMES = re.compile(r'(^\.env(?:\.|$)|secret|credential|password|private[_-]?key|\.(?:pem|key|pfx|p12)$)', re.I)
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in '123456789¹²³'), *(f'LPT{i}' for i in '123456789¹²³')}
router = APIRouter(prefix='/api/project-inspection')
_slot = threading.Lock()


def _name(info):
    name = info.orig_filename
    if name != info.filename or len(name) > 512 or '\\' in name:
        raise ValueError('不安全的 ZIP 路径')
    parts = name.rstrip('/').split('/')
    if len(parts) > 24 or any(not p or p in ('.', '..') or p != unicodedata.normalize('NFC', p) or p.endswith((' ', '.')) or any(c in '<>:"|?*' or unicodedata.category(c).startswith('C') for c in p) or p.split('.')[0].upper() in RESERVED for p in parts):
        raise ValueError('不安全的 ZIP 路径')
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG) or info.flag_bits & 1 or info.create_system == 0 and info.external_attr & 0x400:
        raise ValueError('不支持的 ZIP 成员类型')
    return parts


def validate_members(infos):
    names, prefixes, regular = set(), {}, set()
    for i in infos:
        parts = _name(i)
        path = '/'.join(parts)
        key = path.casefold()
        if key in names:
            raise ValueError('重复 ZIP 路径')
        names.add(key)
        if not i.is_dir():
            regular.add(key)
        for n in range(1, len(parts)+1):
            prefix = '/'.join(parts[:n])
            if prefixes.setdefault(prefix.casefold(), prefix) != prefix:
                raise ValueError('目录大小写冲突')
    if any('/'.join(p.split('/')[:n]) in regular for p in names for n in range(1, len(p.split('/')))):
        raise ValueError('文件与目录路径冲突')


def inspect_archive(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_ARCHIVE:
        raise ValueError('ZIP 大小超限或为空')
    findings, manifest, skipped, markers = [], {}, [], set()
    python_count = python_bytes = tests = 0
    # No source body or matched credential appears in returned findings.
    def add(code, path, line=None):
        if len(findings) >= MAX_FINDINGS:
            raise ValueError('诊断条目超限，请拆分项目')
        findings.append({'code': code, 'path': path, 'line': line})
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        if not infos or len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_TOTAL or any(i.file_size > MAX_FILE for i in infos):
            raise ValueError('ZIP 成员数量或解压大小超限')
        validate_members(infos)
        for i in infos:
            if i.is_dir():
                continue
            path = i.filename
            parts = path.split('/')
            # Do not open known sensitive or generated files; package hash still binds all raw bytes.
            if any(SECRET_NAMES.search(p) for p in parts):
                skipped.append({'path': path, 'reason': 'sensitive_name'})
                add('SENSITIVE_PATH', path)
                continue
            if any(p.casefold() in SKIP_DIRS for p in parts[:-1]):
                skipped.append({'path': path, 'reason': 'excluded_directory'})
                continue
            suffix = PurePosixPath(path).suffix.lower()
            base = parts[-1].lower()
            if base in {'requirements.txt', 'pyproject.toml', 'setup.py', 'setup.cfg', 'package.json', 'package-lock.json', 'poetry.lock', 'uv.lock', 'dockerfile', 'compose.yaml', 'docker-compose.yml', 'readme.md'}:
                markers.add(base)
            if suffix not in {'.py', '.js', '.ts', '.json', '.toml', '.txt', '.md', '.yaml', '.yml', '.ini', '.cfg', '.html', '.css', '.bat', '.ps1', '.sh'} and base != 'dockerfile':
                skipped.append({'path': path, 'reason': 'unsupported_type'})
                continue
            with z.open(i) as f:
                data = f.read(MAX_FILE + 1)
            if len(data) != i.file_size or len(data) > MAX_FILE:
                raise ValueError('ZIP 成员大小异常')
            manifest[path] = hashlib.sha256(data).hexdigest()
            text = data.decode('utf-8', errors='replace')
            if any(p.search(text) for p in PATTERNS):
                add('POSSIBLE_SENSITIVE_CONTENT', path)
            if suffix != '.py':
                continue
            if python_count >= MAX_PYTHON or python_bytes + len(data) > MAX_PY_BYTES:
                skipped.append({'path': path, 'reason': 'python_analysis_budget'})
                continue
            python_count += 1
            python_bytes += len(data)
            if base.startswith('test_') or base.endswith('_test.py'):
                tests += 1
            try:
                tree = ast.parse(data)
            except (SyntaxError, ValueError, UnicodeError, RecursionError) as exc:
                add('PYTHON_PARSE_ERROR', path, getattr(exc, 'lineno', None))
                continue
            # Only actual Python comments, not string literals or docstrings.
            try:
                for token in tokenize.tokenize(io.BytesIO(data).readline):
                    if token.type == tokenize.COMMENT and re.search(r'\b(?:TODO|FIXME|XXX|HACK)\b|待开发|待实现|尚未实现', token.string, re.I):
                        add('TODO_COMMENT_REVIEW', path, token.start[0])
            except (tokenize.TokenError, SyntaxError, UnicodeError):
                add('COMMENT_SCAN_INCOMPLETE', path)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    body = node.body
                    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                        body = body[1:]
                    empty = all(isinstance(n, ast.Pass) or isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and n.value.value is Ellipsis for n in body)
                    decorators = {d.id if isinstance(d, ast.Name) else d.attr if isinstance(d, ast.Attribute) else '' for d in node.decorator_list}
                    if empty and not decorators & {'abstractmethod', 'abstractclassmethod', 'abstractstaticmethod', 'abstractproperty', 'overload'}:
                        add('EMPTY_TEST_REVIEW' if node.name.startswith('test_') else 'EMPTY_FUNCTION_REVIEW', path, node.lineno)
                if isinstance(node, ast.Raise):
                    exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
                    if isinstance(exc, ast.Name) and exc.id == 'NotImplementedError' or isinstance(exc, ast.Attribute) and exc.attr == 'NotImplementedError':
                        add('NOT_IMPLEMENTED_REVIEW', path, node.lineno)
                if isinstance(node, ast.Call):
                    f = node.func
                    if isinstance(f, ast.Name) and f.id in {'eval', 'exec', 'compile', '__import__'}:
                        add('DYNAMIC_EXECUTION_REVIEW', path, node.lineno)
                    if isinstance(f, ast.Attribute) and f.attr in {'system', 'popen', 'loads', 'load'}:
                        add('RISKY_CALL_REVIEW', path, node.lineno)
                if isinstance(node, ast.ExceptHandler) and node.type is None:
                    add('BARE_EXCEPT_REVIEW', path, node.lineno)
    if not manifest:
        raise ValueError('未发现可检查的源码或文本文件')
    if not tests:
        add('NO_PYTHON_TEST_FILE_DETECTED', None)
    return {'schema': 1, 'archive_sha256': hashlib.sha256(raw).hexdigest(), 'file_sha256': manifest,
            'markers': sorted(markers), 'python_files_analyzed': python_count, 'python_test_files_detected': tests,
            'skipped': skipped, 'findings': findings, 'production_ready': False, 'test_evidence': False,
            'limitations': ['仅静态初筛，未运行源码或测试', '欠账提示仅为候选：注释、空函数及未实现异常可能是有意设计；未识别所有占位或缺失功能', '未检查全部语言语义、依赖漏洞、业务正确性或全部敏感数据', '跳过文件内容未验证', '未注册为UDF研发项目或持久保存源码']}


@router.post('/preview')
async def preview(request: Request):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/zip':
        raise HTTPException(415, '请上传 ZIP 文件')
    if not _slot.acquire(blocking=False):
        raise HTTPException(409, '已有项目检查正在进行')
    try:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_ARCHIVE:
                raise HTTPException(413, 'ZIP 超过 25 MB')
            data.extend(chunk)
        try:
            report = await run_in_threadpool(inspect_archive, bytes(data))
        except (ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError) as exc:
            # Exception details from ZIP libraries can contain raw input or file paths.
            raise HTTPException(400, 'ZIP 无效、不安全或超过检查范围') from None
        return JSONResponse(report, headers={'Cache-Control': 'no-store'})
    finally:
        _slot.release()

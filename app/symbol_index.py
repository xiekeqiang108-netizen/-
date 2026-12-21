"""Bounded, read-only Python declaration and syntactic call index (not call resolution)."""
import ast
import io
import zipfile
from . import batch_review as review
from . import project_inspection as legacy
from .outbound_policy import CREDENTIAL_PATTERNS


def index_archive(raw, parse_cache=None):
    if not 0 < len(raw) <= review.ARCHIVE:
        raise ValueError('压缩包大小超限')
    files, skipped = [], []
    unsupported = 0
    budget = 20000
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries = z.infolist()
        if not entries or len(entries) > review.ENTRIES or sum(i.file_size for i in entries) > review.TOTAL:
            raise ValueError('压缩包成员超限')
        legacy.validate_members(entries)
        for info in sorted(entries, key=lambda i: i.filename):
            path = info.filename
            if info.is_dir():
                continue
            if not path.lower().endswith('.py'):
                if any(path.lower().endswith(ext) for ext in review.LANG):
                    unsupported += 1
                continue
            parts = path.split('/')
            reason = None
            if any(legacy.SECRET_NAMES.search(p) for p in parts) or any(p.casefold() in legacy.SKIP_DIRS | {'vendor','target','out','.next'} for p in parts[:-1]):
                reason = 'excluded'
            elif info.file_size > review.MAX_SOURCE or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                reason = 'limit'
            elif budget <= 0:
                reason = 'budget'
            if reason:
                skipped.append({'path': path, 'reason': reason})
                continue
            with z.open(info) as stream:
                data = stream.read(review.MAX_SOURCE + 1)
            if len(data) != info.file_size:
                raise ValueError('成员大小不一致')
            result = parse_cache(data, budget) if parse_cache is not None else parse_source(data, budget)
            if isinstance(result, str):
                skipped.append({'path': path, 'reason': result})
                continue
            symbols, calls, truncated = result
            budget -= len(symbols) + len(calls)
            files.append({'path': path, 'symbols': symbols, 'calls': calls, 'truncated': truncated})
    return {'schema': 1, 'parser': 'python-ast', 'files': files, 'skipped': skipped, 'unsupported_source_files': unsupported, 'partial': bool(unsupported or skipped) or any(f['truncated'] for f in files), 'runtime_resolution': False, 'execution_allowed': False}


def parse_source(data, budget):
    try:
        text = data.decode('utf-8-sig')
        if '\x00' in text or any(p.search(text) for p in CREDENTIAL_PATTERNS):
            return 'sensitive_or_binary'
        tree = ast.parse(text)
    except (UnicodeError, SyntaxError, RecursionError, ValueError):
        return 'parse'
    # Preserve the spelling as a fallback if the binding was shadowed.
    aliases = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom):
            for item in stmt.names:
                if item.asname:
                    aliases.setdefault(item.asname, set()).add(item.name)
    symbols, calls = [], []
    stack = [(tree, '')]
    while stack and budget > 0:
        node, scope = stack.pop()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = '.'.join(filter(None, (scope, node.name)))
            symbols.append({'name': scope, 'kind': type(node).__name__, 'line': node.lineno})
            budget -= 1
        elif isinstance(node, ast.Call):
            # Only syntactic names; never claim the runtime target is known.
            target = node.func
            name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else None
            calls.append({'scope': scope, 'name': name, 'line': node.lineno, 'resolved': False})
            if isinstance(target, ast.Name) and name in aliases and len(aliases[name]) == 1:
                calls[-1]['imported_name'] = next(iter(aliases[name]))
            budget -= 1
        stack.extend((child, scope) for child in reversed(list(ast.iter_child_nodes(node))))
    return symbols, calls, bool(stack)

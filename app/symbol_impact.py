"""Bounded reverse traversal of syntactic candidates, never a resolved graph."""
from collections import defaultdict, deque


def analyze(report, path, name, line):
    files = report['files']
    if len(files) > 6000 or sum(len(f['symbols']) + len(f['calls']) for f in files) > 20000:
        raise ValueError('索引超限')
    root = (path, name, line)
    definitions = {(f['path'], s['name'], s['line']) for f in files for s in f['symbols']}
    if root not in definitions:
        raise ValueError('未找到指定定义')
    by_name = defaultdict(list)
    for f in files:
        for c in f['calls']:
            if c['name'] is not None:
                by_name[c['name']].append((f['path'], c, 'name'))
                if c.get('imported_name') and c['imported_name'] != c['name']:
                    by_name[c['imported_name']].append((f['path'], c, 'import_alias'))
    scopes = defaultdict(list)
    for p, n, l in sorted(definitions):
        scopes[p, n].append((p, n, l))
    queue = deque([(root, 0)])
    seen = {root}
    sites = {}
    expanded_names = set()
    while queue:
        target, depth = queue.popleft()
        short = target[1].rsplit('.', 1)[-1]
        if short in expanded_names:
            continue
        expanded_names.add(short)
        for p, c, basis in by_name[short]:
            key = (p, c['scope'], c['line'])
            sites.setdefault(key, (depth + 1, basis))
            for caller in scopes.pop((p, c['scope']), ()):
                if caller not in seen:
                    seen.add(caller)
                    queue.append((caller, depth + 1))
    affected = [{'path': p, 'scope': s, 'line': l, 'distance': d, 'basis': basis} for (p,s,l),(d,basis) in sorted(sites.items())]
    paths = {p for p,_,_ in sites} | {path}
    return {'schema': 1, 'method': 'syntactic-name-candidates', 'affected_sites': affected,
            'test_candidates': sorted(p for p in paths if p.rsplit('/',1)[-1].startswith('test_') or p.endswith('_test.py')),
            'partial': True, 'requires_full_regression': True, 'execution_allowed': False}

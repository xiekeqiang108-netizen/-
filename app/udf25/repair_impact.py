"""Static before/after impact of a review-only candidate. Never imports user code."""
from collections import defaultdict
from ..import_architecture import analyze
from ..project_inspection import _slot
from ..project_import import canonical
from .workspace import inventory, sha


def _pairs(report):
    return {(e['source'], e['target']) for e in report['edges']}


def _reverse_reach(edges, changed):
    reverse = defaultdict(set)
    for source, target in edges:
        reverse[target].add(source)
    seen = set(changed)
    pending = list(changed)
    while pending:
        for path in reverse[pending.pop()] - seen:
            seen.add(path)
            pending.append(path)
    return seen


def _test_path(path):
    parts = path.split('/')
    name = parts[-1]
    return path.endswith('.py') and ('tests' in parts[:-1] or name.startswith('test_') or name.endswith('_test.py'))


def compare(before, after):
    if not _slot.acquire(blocking=False):
        raise ValueError('已有项目检查正在进行，请稍后重试')
    try:
        old, new = inventory(before), inventory(after)
        changed = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
        a, b = analyze(before, old), analyze(after, new)
        ae, be = _pairs(a), _pairs(b)
        affected_old = _reverse_reach(ae, changed)
        affected_new = _reverse_reach(be, changed)
        affected = affected_old | affected_new
        # A union graph can create hypothetical paths absent from either version;
        # only traverse each version independently.
        def delta(key):
            def index(report):
                return {(x['path'], x['name']) for x in report[key]}
            return [{'path': p, 'name': n} for p, n in sorted(index(b)-index(a))]
        cycles_a = {tuple(g) for g in a['cycle_groups']}
        cycles_b = {tuple(g) for g in b['cycle_groups']}
        result = dict(schema='r06b-impact-v1', baseline_sha256=sha(before), candidate_sha256=sha(after),
                      changed=sorted(changed), affected_before=sorted(affected_old-changed),
                      affected_after=sorted(affected_new-changed), affected=sorted(affected-changed),
                      suggested_tests=sorted(p for p in affected if p in new and _test_path(p)),
                      added_edges=[list(e) for e in sorted(be-ae)], removed_edges=[list(e) for e in sorted(ae-be)],
                      new_cycle_groups=[list(g) for g in sorted(cycles_b-cycles_a)],
                      new_unresolved_imports=delta('unresolved_imports'), new_ambiguous_imports=delta('ambiguous_imports'),
                      parse_errors_before=a['parse_errors'], parse_errors_after=b['parse_errors'],
                      ambiguous_imports_before=len(a['ambiguous_imports']), ambiguous_imports_after=len(b['ambiguous_imports']),
                      indexed_before=a['python_files'], indexed_after=b['python_files'],
                      full_regression_required=True, execution_allowed=False, test_evidence=False,
                      limitations=['仅基于 Python 静态导入，不分析动态加载、函数调用、UI 或运行时行为。',
                                   '歧义导入和解析失败可能导致漏检；未解析导入不等于依赖缺失。',
                                   '建议测试仅是线索，不是完整覆盖或验收证明。'])
        result['fingerprint'] = sha(canonical(result).encode())
        return result
    finally:
        _slot.release()

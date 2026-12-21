"""Bounded metadata-only context selection; no source text or execution authority."""
from .symbol_impact import analyze


def select_context(report, path, name, line, *, limit=40):
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('上下文数量超限')
    impact = analyze(report, path, name, line)
    sites = sorted(impact['affected_sites'], key=lambda s: (s['distance'], s['path'], s['line'], s['scope']))
    return {'schema': 1, 'target': {'path': path, 'name': name, 'line': line},
            'candidate_sites': sites[:limit], 'candidate_count': len(sites),
            'test_candidates': impact['test_candidates'][:limit],
            'test_candidate_count': len(impact['test_candidates']),
            'truncated': len(sites) > limit or len(impact['test_candidates']) > limit,
            'partial': True, 'source_included': False, 'execution_allowed': False,
            'requires_full_regression': True}

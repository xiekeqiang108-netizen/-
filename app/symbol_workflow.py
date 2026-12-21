"""Read-only local orchestration; caller must authorize project and cache location."""
from .symbol_index import index_archive
from .symbol_incremental import incremental_index
from .symbol_context import select_context


def analyze_project(raw, *, target=None, cache_db=None, project=None, limit=40):
    if (cache_db is None) != (project is None):
        raise ValueError('缓存路径和项目标识必须同时提供')
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('上下文数量超限')
    if target is not None and (not isinstance(target, dict) or set(target) != {'path','name','line'}):
        raise ValueError('目标格式无效')
    if cache_db is None:
        report, stats = index_archive(raw), None
    else:
        report, stats = incremental_index(cache_db, project, raw)
    context = select_context(report, **target, limit=limit) if target is not None else None
    return {'schema': 1, 'index': report, 'cache': stats, 'context': context,
            'execution_allowed': False, 'requires_full_regression': True}

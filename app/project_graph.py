"""Pure static dependency index; no execution, persistence or network access."""
from collections import defaultdict


def summarize(graph, coverage):
    reverse = defaultdict(set)
    for source, targets in graph.items():
        for target in targets:
            reverse[target].add(source)
    return {
        'schema': 1,
        'nodes': sorted(graph),
        'edges': [[s, t] for s in sorted(graph) for t in sorted(graph[s])],
        'most_referenced': [{'path': p, 'direct_dependents': len(reverse[p])}
                            for p in sorted(reverse, key=lambda p: (-len(reverse[p]), p))[:20]],
        'partial': any(coverage.get(p) != 'imports' for p in graph),
        'execution_allowed': False,
    }

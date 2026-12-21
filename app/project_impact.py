"""Read-only impact hints from a static dependency index, never execution authority."""
from collections import defaultdict, deque


def analyze_impact(index, changed, *, max_nodes=6000):
    if not isinstance(index, dict) or index.get('schema') != 1:
        raise ValueError('Unsupported dependency index')
    nodes, edges = index.get('nodes'), index.get('edges')
    if not isinstance(nodes, list) or len(nodes) > max_nodes or any(not isinstance(n, str) for n in nodes):
        raise ValueError('Invalid nodes')
    if not isinstance(edges, list) or len(edges) > 40000:
        raise ValueError('Invalid edges')
    if not isinstance(changed, (list, tuple)) or not changed or len(changed) > max_nodes or any(not isinstance(n, str) for n in changed):
        raise ValueError('Invalid changed paths')
    known = set(nodes)
    reverse = defaultdict(set)
    for edge in edges:
        if not isinstance(edge, (list, tuple)) or len(edge) != 2 or any(not isinstance(n, str) or n not in known for n in edge):
            raise ValueError('Invalid edge')
        source, target = edge
        reverse[target].add(source)
    roots = set(changed) & known
    distance = dict.fromkeys(roots, 0)
    queue = deque(sorted(roots))
    while queue:
        for dependent in sorted(reverse[queue[0]]):
            if dependent not in distance:
                distance[dependent] = distance[queue[0]] + 1
                queue.append(dependent)
        queue.popleft()
    affected = sorted(distance.keys() - roots, key=lambda n: (distance[n], n))
    def test_name(path):
        name = path.rsplit('/', 1)[-1]
        return name.startswith('test_') or name.endswith(('_test.py', '.test.js', '.test.ts', '.spec.js', '.spec.ts')) or 'tests' in path.split('/')
    return {'schema': 1, 'changed': sorted(set(changed)), 'unknown': sorted(set(changed)-known),
            'affected': [{'path': n, 'distance': distance[n]} for n in affected],
            'test_candidates': sorted(n for n in distance if test_name(n)),
            'index_partial': index.get('partial') is not False,
            'requires_full_regression': True, 'execution_allowed': False,
            'limitations': ['Static imports only; dynamic calls and unindexed files may be missed.', 'Test candidates are hints, not coverage evidence.']}

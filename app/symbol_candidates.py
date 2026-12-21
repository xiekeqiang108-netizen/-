"""Conservative name-based candidate lookup; never a resolved call graph."""
from collections import defaultdict


def attach_candidates(report):
    lookup = defaultdict(list)
    for file in report['files']:
        for symbol in file['symbols']:
            lookup[symbol['name'].rsplit('.', 1)[-1]].append({
                'path': file['path'], 'name': symbol['name'], 'line': symbol['line']})
    counts = dict(unique=0, ambiguous=0, unknown=0)
    for file in report['files']:
        for call in file['calls']:
            matches = lookup.get(call['name'], ())
            status = 'unique' if len(matches) == 1 else 'ambiguous' if matches else 'unknown'
            counts[status] += 1
            call['candidate_status'] = status
            call['candidate_count'] = len(matches)
            call['candidates'] = list(matches[:5])
            call['resolved'] = False
    report['candidate_summary'] = counts
    report['candidate_method'] = 'unqualified-name-only'
    report['requires_full_regression'] = True
    return report

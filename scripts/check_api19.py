"""Compare OpenAPI contracts, allowing only consistent component renames."""
import argparse
import json
from pathlib import Path

PREFIX = '#/components/schemas/'


def compare(before, after):
    mapping, reverse, errors = {}, {}, []
    old = before.get('components', {}).get('schemas', {})
    new = after.get('components', {}).get('schemas', {})

    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            if a.keys() != b.keys():
                errors.append(path + ': keys differ')
                return
            for k in sorted(a):
                x, y = a[k], b[k]
                if k == '$ref' and isinstance(x, str) and isinstance(y, str) and x.startswith(PREFIX) and y.startswith(PREFIX):
                    s, t = x[len(PREFIX):], y[len(PREFIX):]
                    if s not in old or t not in new:
                        errors.append(path + ': unresolved schema reference')
                    elif s in mapping or t in reverse:
                        if mapping.get(s) != t or reverse.get(t) != s:
                            errors.append(path + ': inconsistent schema mapping')
                    else:
                        mapping[s], reverse[t] = t, s
                        visit(old[s], new[t], 'schema/' + s)
                else:
                    visit(x, y, path + '/' + k)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                errors.append(path + ': list length differs')
            else:
                for i, (x, y) in enumerate(zip(a, b)):
                    visit(x, y, path + '/' + str(i))
        elif type(a) != type(b) or a != b:
            errors.append(path + ': value differs')

    def rest(doc):
        return {**doc, 'components': {k: v for k, v in doc.get('components', {}).items() if k != 'schemas'}}
    visit(rest(before), rest(after), '')
    for s in sorted(old.keys() - mapping.keys()):
        if s in new and s not in reverse:
            mapping[s], reverse[s] = s, s
            visit(old[s], new[s], 'schema/' + s)
    if old.keys() - mapping.keys() or new.keys() - reverse.keys():
        errors.append('unmatched schemas')
    return {'exact': before == after, 'structural_match': not errors, 'renames': {s:t for s,t in mapping.items() if s != t}, 'errors': errors}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    args = p.parse_args()
    result = compare(json.loads(args.before.read_text(encoding='utf-8')), json.loads(args.after.read_text(encoding='utf-8')))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['structural_match'] else 1)

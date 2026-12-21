"""Offline paired candidate preparation from one reviewed release package.
No candidate execution, merge, model call or test-success claim is performed.
Stop all workspace writers before using this module; it is not a sandbox.
"""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
from .release import read_package
from .quality import protected, digest
from .path_guard import linked

LIMIT = 2_000_000


def hashes(payload):
    return {name: hashlib.sha256(data).hexdigest() for name, data in sorted(payload.items())}


def checked_path(path):
    path = Path(os.path.abspath(path))
    if any(linked(p) for p in (path, *path.parents)):
        raise ValueError('Linked path denied')
    return path


def plan(package, package_sha256, specification):
    package = checked_path(package)
    record, payload, package_hash = read_package(package, package_sha256)
    payload.pop('release_manifest.json')
    if not isinstance(specification, dict) or set(specification) != {'editable', 'A', 'B'}:
        raise ValueError('Expected editable, A, B')
    editable = specification['editable']
    if (not isinstance(editable, list) or not 1 <= len(editable) <= 32
        or not all(isinstance(n, str) and n in payload and n.endswith('.py') and not protected(n) for n in editable)
        or len(set(editable)) != len(editable)):
        raise ValueError('Editable files must be explicitly selected existing non-test Python files')
    if not any(protected(n) and n.endswith('.py') and (Path(n).name.startswith('test_') or Path(n).name.endswith('_test.py')) for n in payload):
        raise ValueError('Reviewed baseline must include tests')
    variants = {}
    for arm in ('A', 'B'):
        changes = specification[arm]
        if not isinstance(changes, dict) or not set(changes) <= set(editable):
            raise ValueError('Candidate changes outside editable allowlist')
        candidate = dict(payload)
        for name, text in changes.items():
            if not isinstance(text, str):
                raise ValueError('Candidate must be text')
            data = text.encode('utf-8')
            if len(data) > LIMIT or b'\x00' in data:
                raise ValueError('Candidate size or content invalid')
            candidate[name] = data
        if sum(map(len, candidate.values())) > 20_000_000:
            raise ValueError('Candidate size limit')
        variants[arm] = candidate
    summary = {'protocol':'paired-workspace-v1', 'package_sha256':package_hash,
               'baseline':hashes(payload), 'editable':sorted(editable),
               'protected':sorted(n for n in payload if n not in editable),
               'candidates':{arm:hashes(data) for arm,data in variants.items()}}
    return summary, variants


def preview(package, package_sha256, specification):
    summary, _ = plan(package, package_sha256, specification)
    return {'plan':summary, 'fingerprint':digest(summary), 'status':'preview_only'}


def prepare(package, package_sha256, specification, destination, approval):
    summary, variants = plan(package, package_sha256, specification)
    if digest(summary) != approval:
        raise ValueError('Approval fingerprint mismatch')
    destination = checked_path(destination)
    if not destination.parent.is_dir():
        raise ValueError('Destination parent must exist')
    destination.mkdir(exist_ok=False)
    # Separate physical files, no links. Partial preparation remains blocked by missing record.
    for arm, payload in variants.items():
        root = destination / arm
        root.mkdir()
        for name, data in payload.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as handle:
                handle.write(data)
    record = {'plan':summary,'fingerprint':approval,'status':'prepared_not_tested'}
    with (destination/'pair.json').open('x', encoding='utf-8') as handle:
        json.dump(record,handle,indent=2)
    return verify(package, package_sha256, specification, destination, approval)


def scan(root, expected):
    root = checked_path(root)
    if not root.is_dir():
        raise ValueError('Missing workspace')
    actual = {}
    expected_dirs = {str(parent.as_posix()) for name in expected for parent in Path(name).parents if str(parent) != '.'}
    # No ignored paths: caches, extra modules, test changes, links and special files fail closed.
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            p = Path(directory)/name
            if linked(p) or p.relative_to(root).as_posix() not in expected_dirs:
                raise ValueError('Unexpected or linked directory')
        for name in files:
            p = Path(directory)/name
            rel = p.relative_to(root).as_posix()
            info = p.lstat()
            if rel not in expected or linked(p) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
                raise ValueError('Unexpected or unsafe file')
            with p.open('rb') as handle:
                data = handle.read(LIMIT+1)
            actual[rel] = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ValueError('Candidate integrity mismatch')


def verify(package, package_sha256, specification, destination, approval):
    summary, _ = plan(package, package_sha256, specification)
    if digest(summary) != approval:
        raise ValueError('Approval fingerprint mismatch')
    destination = checked_path(destination)
    if set(p.name for p in destination.iterdir()) != {'A','B','pair.json'}:
        raise ValueError('Incomplete or unexpected pair workspace')
    receipt = checked_path(destination/'pair.json')
    info = receipt.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        raise ValueError('Unsafe receipt')
    with receipt.open('rb') as handle:
        stored = json.loads(handle.read(LIMIT+1))
    if stored != {'plan':summary,'fingerprint':approval,'status':'prepared_not_tested'}:
        raise ValueError('Receipt mismatch')
    for arm in ('A','B'):
        scan(destination/arm, summary['candidates'][arm])
    return {'fingerprint':approval,'status':'verified_not_tested','production_ready':False,
            'protected_file_count':len(summary['protected']), 'candidate_file_counts':{arm:len(summary['candidates'][arm]) for arm in ('A','B')}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['preview','prepare','verify'])
    p.add_argument('package'); p.add_argument('specification'); p.add_argument('--package-sha256',required=True)
    p.add_argument('--destination'); p.add_argument('--approve'); p.add_argument('--confirm-offline',action='store_true')
    a = p.parse_args()
    if not a.confirm_offline: p.error('Stop UDF and other writers; confirm offline')
    with checked_path(a.specification).open('rb') as f:
        raw = f.read(8_000_001)
    if len(raw)>8_000_000: p.error('Specification too large')
    spec = json.loads(raw)
    if a.action == 'preview': result = preview(a.package,a.package_sha256,spec)
    else:
        if not a.destination or not a.approve: p.error('Destination and reviewed fingerprint required')
        result = (prepare if a.action=='prepare' else verify)(a.package,a.package_sha256,spec,a.destination,a.approve)
    print(json.dumps(result,indent=2))

if __name__ == '__main__': main()

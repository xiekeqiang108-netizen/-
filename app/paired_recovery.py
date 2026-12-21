"""Offline, operator-approved recovery of one interrupted paired container.
Never resumes execution, trusts a test outcome, or removes by name.
Requires exclusive operator access and the original Docker daemon.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from .paired_workspace import checked_path
from .quality import digest
from .docker_runner import run_bounded

LABEL = 'com.udf.paired-recovery'
FMT = '{{json .Id}}\n{{json .Name}}\n{{json .Image}}\n{{json (index .Config.Labels "' + LABEL + '")}}'


def read_record(path, arm):
    path = checked_path(path)
    if arm not in ('A', 'B') or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('Invalid recovery report or arm')
    with path.open('rb') as f:
        raw = f.read(128001)
    if len(raw) > 128000:
        raise ValueError('Report too large')
    record = json.loads(raw)
    entry = record.get('arms', {}).get(arm, {})
    plan = record.get('plan', {})
    if (record.get('status') not in ('running', 'blocked') or
            entry.get('status') not in ('running', 'timeout', 'output_limit', 'runner_error') or
            record.get('fingerprint') != digest(plan) or
            plan.get('protocol') != 'paired-docker-v1'):
        raise ValueError('Not an eligible interrupted execution')
    name, image, marker = entry.get('container'), plan.get('image'), entry.get('recovery_marker')
    for value, pattern in ((name, r'udf-test-[0-9a-f]{32}'), (image, r'sha256:[0-9a-f]{64}'), (marker, r'[0-9a-f]{64}')):
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError('Missing or invalid recovery identity; legacy reports need manual review')
    return path, hashlib.sha256(raw).hexdigest(), name, image, marker


def preview(report, arm):
    path, sha, name, image, marker = read_record(report, arm)
    result = run_bounded(['docker', 'container', 'inspect', '--format', FMT, name], cwd=path.parent, timeout=10)
    if result.returncode != 0:
        raise ValueError('Container identity unavailable; absence not confirmed')
    try:
        cid, found_name, found_image, found_marker = map(json.loads, result.stdout.splitlines())
    except (ValueError, TypeError) as exc:
        raise ValueError('Invalid inspect response') from exc
    if (not isinstance(cid, str) or not re.fullmatch(r'[0-9a-f]{64}', cid) or
            (found_name, found_image, found_marker) != ('/' + name, image, marker)):
        raise ValueError('Container identity mismatch')
    plan = {'protocol':'paired-recovery-v1', 'report_path':str(path), 'report_sha256':sha,
            'arm':arm, 'container_id':cid, 'name':name, 'image':image, 'marker':marker}
    return {'plan':plan, 'fingerprint':digest(plan), 'status':'preview_only'}


def recover(report, arm, approval, journal):
    current = preview(report, arm)
    if current['fingerprint'] != approval:
        raise ValueError('Recovery approval mismatch')
    journal = checked_path(journal)
    # Exclusive journal BEFORE destructive action. Interrupted recovery is not retried blindly.
    with journal.open('x', encoding='utf-8') as f:
        json.dump({**current, 'status':'removal_requested'}, f); f.flush(); os.fsync(f.fileno())
    result = {**current, 'status':'removal_unconfirmed', 'trusted_scoring':False}
    try:
        if preview(report, arm) != current:
            raise ValueError('Recovery evidence changed')
        removed = run_bounded(['docker', 'container', 'rm', '-f', current['plan']['container_id']], cwd=journal.parent, timeout=10)
        if removed.returncode == 0:
            result['status'] = 'removal_reported_success'
    except Exception:
        pass
    # Append instead of replacing the pre-action journal. Original execution report unchanged.
    with journal.open('a', encoding='utf-8') as f:
        f.write('\n'); json.dump(result, f); f.write('\n'); f.flush(); os.fsync(f.fileno())
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['preview','recover']); p.add_argument('report'); p.add_argument('arm', choices=['A','B'])
    p.add_argument('--approve'); p.add_argument('--journal'); p.add_argument('--confirm-offline', action='store_true')
    a = p.parse_args()
    if not a.confirm_offline: p.error('Stop UDF and other writers; confirm original Docker daemon and offline access')
    if a.action == 'preview': result = preview(a.report, a.arm)
    else:
        if not a.approve or not a.journal: p.error('Explicit approval and new journal required')
        result = recover(a.report, a.arm, a.approve, a.journal)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] in ('preview_only','removal_reported_success') else 1

if __name__ == '__main__': raise SystemExit(main())

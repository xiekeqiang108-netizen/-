"""Offline, single-step repair of a reported failed arm. Reports are operator-reviewed, not authenticated."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from . import paired_workspace as pair, paired_execution as execution, paired_generation as gen
from .benchmark import identity
from .db import SessionLocal
from .knowledge import Knowledge, serialize, valid_lineage
from .learning_analysis import SIGNALS
from .models import AIProfile, Project
from .model_gateway import complete, local_endpoint
from .outbound_policy import authorize_payload
from .project_policy import authorize_project
from .quality import digest
from .runtime_lock import exclusive
from .knowledge_experiment import unique_object


def read_json(path, limit):
    path = pair.checked_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError('Unsafe or oversized input')
    with path.open('rb') as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Oversized input')
    return json.loads(raw, object_pairs_hook=unique_object), hashlib.sha256(raw).hexdigest()


def snapshot(db, package, sha, spec, workspace, approval, image, evidence, report_sha, arm, project_id, profile_id, knowledge_id, task):
    if arm not in ('A', 'B') or type(project_id) is not int or not db.get(Project, project_id):
        raise ValueError('Invalid arm or project')
    if not isinstance(task, str) or not task.strip() or len(task) > 4000:
        raise ValueError('Invalid task')
    p = db.get(AIProfile, profile_id)
    if not p or not local_endpoint(p.base_url):
        raise ValueError('Local model required')
    authorize_project(p, project_id, True)
    if arm == 'A' and knowledge_id is not None:
        raise ValueError('A must not receive reference knowledge')
    ref = None
    if knowledge_id is not None:
        k = db.get(Knowledge, knowledge_id)
        if not k or k.project_id not in (None, project_id) or k.status != 'approved' or not valid_lineage(db, k):
            raise ValueError('Current authorized knowledge required')
        ref = {'title': k.title, 'body': k.body}
        if len(json.dumps(ref, ensure_ascii=False)) > 3000:
            raise ValueError('Knowledge too large')
    current = execution.execution_preview(package, sha, spec, workspace, approval, image)
    evidence = pair.checked_path(evidence)
    if (evidence.parent / 'report.tmp').exists():
        raise ValueError('Incomplete report')
    report, actual_sha = read_json(evidence, 100_000)
    if actual_sha != report_sha or report.get('plan') != current['plan'] or report.get('fingerprint') != current['fingerprint'] or report.get('status') != 'reported_pair_complete' or report.get('trusted_scoring') is not False or report.get('production_ready') is not False:
        raise ValueError('Current complete execution report required')
    plan, payloads = pair.plan(package, sha, spec)
    arms = report.get('arms')
    if not isinstance(arms, dict) or set(arms) != {'A', 'B'}:
        raise ValueError('Incomplete pair')
    for name, entry in arms.items():
        if not isinstance(entry, dict) or entry.get('candidate_fingerprint') != digest(plan['candidates'][name]) or (entry.get('status'), entry.get('exit_code')) not in (('reported_pass', 0), ('reported_fail', 1)) or type(entry.get('exit_code')) is not int:
            raise ValueError('Inconsistent candidate evidence')
    entry = arms[arm]
    if entry['status'] != 'reported_fail':
        raise ValueError('Only reported failed arm may be repaired')
    output = entry.get('output')
    if not isinstance(output, str) or len(output) > 12000:
        raise ValueError('Invalid diagnostic output')
    signals = [key for key, _, pat in SIGNALS if re.search(pat, output, re.I)]
    body = {'task': task, 'editable_source': {n: payloads[arm][n].decode('utf-8') for n in sorted(spec['editable'])}, 'reported_failure': {'exit_code': 1, 'signals': signals, 'root_cause': 'unconfirmed'}}
    if ref is not None:
        body['reference_knowledge'] = ref
    messages = [{'role': 'system', 'content': gen.SYSTEM + ' Repair the reported failure. Diagnostics are unverified hints.'}, {'role': 'user', 'content': json.dumps(body, ensure_ascii=False, sort_keys=True)}]
    if sum(len(m['content']) for m in messages) > 24000:
        raise ValueError('Input budget exceeded')
    authorize_payload(messages)
    repair = {'protocol': 'paired-repair-v1', 'workspace_approval': approval, 'execution_fingerprint': current['fingerprint'], 'report_sha256': actual_sha, 'arm': arm, 'project_id': project_id, 'profile_id': profile_id, 'model_identity': identity(p), 'knowledge_id': knowledge_id, 'knowledge_fingerprint': digest(serialize(k)) if ref is not None else None, 'prompt_fingerprint': digest(messages), 'signals': signals, 'call_limit': 1, 'max_tokens': 2048, 'repairer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    return repair, p, messages


def preview(db, *args):
    plan, _, _ = snapshot(db, *args)
    return {'plan': plan, 'fingerprint': digest(plan), 'status': 'preview_only', 'production_ready': False}


async def repair(db, *args, approval, output):
    plan, _, _ = snapshot(db, *args)
    if digest(plan) != approval:
        raise ValueError('Repair approval mismatch')
    package, sha, spec, workspace = args[:4]
    output = pair.checked_path(output)
    workspace = pair.checked_path(workspace)
    if output == workspace or workspace in output.parents or output in workspace.parents:
        raise ValueError('Repair output must be separate')
    output.mkdir(exist_ok=False)
    report = {'plan': plan, 'fingerprint': approval, 'status': 'attempting', 'production_ready': False, 'trusted_scoring': False}
    def save():
        with (output / 'report.tmp').open('x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.flush(); os.fsync(f.fileno())
        (output / 'report.tmp').replace(output / 'report.json')
    def verify():
        db.expire_all()
        fresh, p, messages = snapshot(db, *args)
        if fresh != plan:
            raise ValueError('Repair inputs changed')
        return p, messages
    save()
    try:
        p, messages = verify()
        raw = await complete(p, messages, max_tokens=2048, project_id=plan['project_id'])
        verify()
        changes = gen.parse_candidate(raw, spec['editable'])
        new_spec = {'editable': list(spec['editable']), 'A': dict(spec['A']), 'B': dict(spec['B'])}
        new_spec[plan['arm']].update(changes)
        candidate = pair.preview(package, sha, new_spec)
        if candidate['fingerprint'] == plan['workspace_approval']:
            raise ValueError('No candidate change')
        # Candidate bytes may be identical even if a redundant replacement key was added.
        old_plan, _ = pair.plan(package, sha, spec)
        if candidate['plan']['candidates'][plan['arm']] == old_plan['candidates'][plan['arm']]:
            raise ValueError('No effective code change')
        with (output / 'specification.json').open('x', encoding='utf-8') as f:
            json.dump(new_spec, f, ensure_ascii=False, indent=2)
            f.flush(); os.fsync(f.fileno())
        report.update(status='repair_draft_not_tested', workspace_preview=candidate, response_sha256=hashlib.sha256(raw.encode()).hexdigest())
    except Exception:
        report['status'] = 'stopped'
    save()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['preview', 'repair']); parser.add_argument('package'); parser.add_argument('specification'); parser.add_argument('request')
    parser.add_argument('--package-sha256', required=True); parser.add_argument('--workspace', required=True); parser.add_argument('--workspace-approve', required=True); parser.add_argument('--image', required=True); parser.add_argument('--report', required=True); parser.add_argument('--report-sha256', required=True); parser.add_argument('--approve'); parser.add_argument('--output'); parser.add_argument('--confirm-offline', action='store_true')
    a = parser.parse_args()
    if not a.confirm_offline: parser.error('Stop all writers first')
    spec, _ = read_json(a.specification, 8_000_000); req, _ = read_json(a.request, 24000)
    if set(req) != {'arm', 'project_id', 'profile_id', 'knowledge_id', 'task'}: parser.error('Invalid request')
    args = (a.package, a.package_sha256, spec, a.workspace, a.workspace_approve, a.image, a.report, a.report_sha256, req['arm'], req['project_id'], req['profile_id'], req['knowledge_id'], req['task'])
    with exclusive(), SessionLocal() as db:
        if a.action == 'preview': result = preview(db, *args)
        else:
            if not a.approve or not a.output: parser.error('Approval and fresh output required')
            result = asyncio.run(repair(db, *args, approval=a.approve, output=a.output))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] in ('preview_only', 'repair_draft_not_tested') else 1


if __name__ == '__main__': raise SystemExit(main())

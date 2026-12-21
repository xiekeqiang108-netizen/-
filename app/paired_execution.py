"""Offline paired Docker execution. Reported pytest status is not trusted approval evidence.
Requires an reviewed immutable local image, a prepared pair, and exclusive offline access.
"""
import argparse
import json
import os
import re
import subprocess
import secrets
from pathlib import Path
from . import paired_workspace as pair
from .docker_runner import docker_test_command, cleanup_test_container, run_bounded, RunnerOutputLimit
from .quality import digest
from .paired_recovery import LABEL


def execution_preview(package, sha, spec, workspace, approval, image):
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image):
        raise ValueError('Immutable local Docker image ID required')
    pair.verify(package, sha, spec, workspace, approval)
    plan = {'protocol':'paired-docker-v1','workspace_approval':approval,'image':image,
            'timeout_seconds':180,'runner_sha256': __import__('hashlib').sha256(Path(__file__).with_name('docker_runner.py').read_bytes()).hexdigest(),
            'execution_sha256':__import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest()}
    return {'plan':plan,'fingerprint':digest(plan)}


def execute(package, sha, spec, workspace, approval, image, execution_approval, output):
    preview = execution_preview(package,sha,spec,workspace,approval,image)
    if preview['fingerprint'] != execution_approval:
        raise ValueError('Execution approval mismatch')
    workspace = pair.checked_path(workspace)
    output = pair.checked_path(output)
    if output == workspace or workspace in output.parents or output in workspace.parents:
        raise ValueError('Evidence directory must be separate from workspace')
    output.mkdir(exist_ok=False)
    report = {**preview,'status':'running','arms':{},'production_ready':False,'trusted_scoring':False}
    def save():
        temporary=output/'report.tmp'
        with temporary.open('x',encoding='utf-8') as f:
            json.dump(report,f,indent=2); f.flush(); os.fsync(f.fileno())
        temporary.replace(output/'report.json')
    def verify():
        pair.verify(package,sha,spec,workspace,approval)
    save()
    for arm in ('A','B'):
        try:
            verify()
        except (ValueError,OSError):
            report['status']='integrity_failed'; save(); return report
        command = docker_test_command(workspace/arm,image)
        marker = secrets.token_hex(32)
        command[3:3] = ['--pull','never','--label',LABEL+'='+marker]
        entry={'status':'running','recovery_marker':marker,'container':command[command.index('--name')+1],
               'candidate_fingerprint':digest(pair.plan(package,sha,spec)[0]['candidates'][arm])}
        report['arms'][arm]=entry; save()
        try:
            result=run_bounded(command,cwd=workspace/arm,capture_output=True,text=True,timeout=180,shell=False)
            entry.update(exit_code=result.returncode,status='reported_pass' if result.returncode==0 else 'reported_fail' if result.returncode==1 else 'runner_error',
                         output=((result.stdout or '')+'\n'+(result.stderr or ''))[-12000:])
        except FileNotFoundError:
            entry.update(status='docker_unavailable',exit_code=None)
        except subprocess.TimeoutExpired:
            entry.update(status='timeout',exit_code=None,cleanup=cleanup_test_container(command))
        except RunnerOutputLimit:
            entry.update(status='output_limit',exit_code=None,cleanup=cleanup_test_container(command))
        except Exception:
            entry.update(status='runner_error',exit_code=None,cleanup=cleanup_test_container(command))
        try:
            verify()
        except (ValueError,OSError):
            entry['status']='integrity_failed'
        if entry['status'] not in ('reported_pass','reported_fail'):
            report['status']='blocked'; save(); return report
        save()
    report['status']='reported_pair_complete'; save(); return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['preview','run']); p.add_argument('package');p.add_argument('specification')
    p.add_argument('--package-sha256',required=True);p.add_argument('--destination',required=True);p.add_argument('--approve',required=True)
    p.add_argument('--image',required=True);p.add_argument('--execution-approve');p.add_argument('--output');p.add_argument('--confirm-offline',action='store_true')
    a=p.parse_args()
    if not a.confirm_offline:p.error('Stop all workspace writers and confirm offline')
    with pair.checked_path(a.specification).open('rb') as f: raw=f.read(8_000_001)
    if len(raw)>8_000_000:p.error('Specification too large')
    spec=json.loads(raw); args=(a.package,a.package_sha256,spec,a.destination,a.approve,a.image)
    if a.action=='preview': result=execution_preview(*args)
    else:
        if not a.execution_approve or not a.output:p.error('Execution approval and separate output directory required')
        result=execute(*args,a.execution_approve,a.output)
    print(json.dumps(result,indent=2));return 0 if a.action=='preview' or result['status']=='reported_pair_complete' else 1

if __name__=='__main__':raise SystemExit(main())

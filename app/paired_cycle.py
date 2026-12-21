"""Bounded offline repair session. Each draft and retest requires explicit approval.
Trusted administrator, exclusive offline access; not an authenticated global ledger.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
from . import paired_repair as repair, paired_workspace as pair, paired_execution as execution
from .quality import digest
from .runtime_lock import exclusive


def save(root, state):
    with (root/'state.tmp').open('x', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.flush(); os.fsync(f.fileno())
    (root/'state.tmp').replace(root/'state.json')


def load(root):
    if (root/'state.tmp').exists():
        raise ValueError('Interrupted state write; manual inspection required')
    state, _ = repair.read_json(root/'state.json', 9_000_000)
    validate_state(root, state)
    return state


def validate_state(root, s):
    # Structural consistency only, not authentication against a trusted administrator.
    if not isinstance(s, dict) or s.get('protocol') != 'paired-cycle-v1':
        raise ValueError('Invalid session protocol')
    limit, attempts = s.get('limit'), s.get('attempts')
    status, history, args = s.get('status'), s.get('history'), s.get('args')
    if (type(limit) is not int or not 1 <= limit <= 3 or type(attempts) is not int
            or not 0 <= attempts <= limit or not isinstance(history, list)
            or not isinstance(args, list) or len(args) != 13
            or s.get('production_ready') is not False or s.get('trusted_scoring') is not False):
        raise ValueError('Invalid session state')
    if status not in ('ready','attempting','awaiting_retest','retesting','stopped','budget_exhausted','reported_pass_not_verified'):
        raise ValueError('Invalid session status')
    expected = attempts - 1 if status == 'attempting' else attempts
    if expected < 0 or len(history) != expected or any(not isinstance(h, dict) or h.get('round') != i for i,h in enumerate(history,1)):
        raise ValueError('Invalid session history')
    if ((status == 'ready' and attempts >= limit) or (status == 'budget_exhausted' and attempts != limit)
            or (status != 'ready' and attempts == 0)):
        raise ValueError('Invalid session budget')
    actual = {p.name for p in root.iterdir() if p.name.startswith('round-')}
    if actual != {f'round-{i:02}' for i in range(1, attempts+1)}:
        raise ValueError('Session round directories inconsistent')
    for name in actual:
        if not pair.checked_path(root/name).is_dir():
            raise ValueError('Invalid round directory')
    if status in ('awaiting_retest','retesting') and (not history or history[-1].get('draft_status') != 'repair_draft_not_tested' or not isinstance(s.get('draft_sha256'),str)):
        raise ValueError('Missing draft evidence')


def inspect(root):
    root = pair.checked_path(root)
    with exclusive(root):
        s = load(root)
        actions = {'ready':'preview','awaiting_retest':'preview-retest'}
        return {'status':s['status'], 'attempts':s['attempts'], 'limit':s['limit'],
                'remaining':s['limit']-s['attempts'], 'next_action':actions.get(s['status'],'manual-review'),
                'history':s['history'], 'production_ready':False, 'trusted_scoring':False}


def start(db, args, root, approval, limit=3):
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ValueError('Repair budget must be 1..3')
    plan = repair.preview(db, *args)
    if plan['fingerprint'] != approval:
        raise ValueError('Initial approval mismatch')
    root = pair.checked_path(root).resolve()
    workspace = pair.checked_path(args[3]).resolve()
    if root == workspace or root in workspace.parents or workspace in root.parents:
        raise ValueError('Session must be separate from initial workspace')
    root.mkdir(exist_ok=False)
    a = list(args)
    for i in (0, 3, 6): a[i] = str(pair.checked_path(a[i]).resolve())
    state = {'protocol':'paired-cycle-v1','limit':limit,'attempts':0,'status':'ready','args':a,
             'initial_model':plan['plan']['model_identity'],'initial_knowledge':plan['plan']['knowledge_fingerprint'],
             'history':[], 'production_ready':False, 'trusted_scoring':False}
    save(root, state)
    return state


def current_preview(db, state):
    p = repair.preview(db, *state['args'])
    if p['plan']['model_identity'] != state['initial_model'] or p['plan']['knowledge_fingerprint'] != state['initial_knowledge']:
        raise ValueError('Session model or knowledge changed')
    return p


def preview(db, root):
    root = pair.checked_path(root)
    with exclusive(root):
        s = load(root)
        if s['status'] != 'ready' or s['attempts'] >= s['limit']:
            raise ValueError('Session not ready or budget exhausted')
        p = current_preview(db,s)
        return {'repair':p,'fingerprint':digest({'state':s,'repair':p}), 'remaining':s['limit']-s['attempts']}


async def next_draft(db, root, approval):
    root = pair.checked_path(root)
    with exclusive(root):
        s = load(root)
        if s['status'] != 'ready' or s['attempts'] >= s['limit']:
            raise ValueError('Session not ready or budget exhausted')
        p = current_preview(db,s)
        if digest({'state':s,'repair':p}) != approval:
            raise ValueError('Session approval mismatch')
        s['attempts'] += 1
        folder = root/f"round-{s['attempts']:02}"
        folder.mkdir(exist_ok=False)
        s['status']='attempting'; save(root,s)
        result = await repair.repair(db,*s['args'],approval=p['fingerprint'],output=folder/'draft')
        s['history'].append({'round':s['attempts'],'draft_status':result['status']})
        if result['status']=='repair_draft_not_tested':
            _, sha = repair.read_json(folder/'draft/report.json',100_000)
            s['draft_sha256']=sha; s['status']='awaiting_retest'
        else: s['status']='stopped'
        save(root,s); return s


def retest_plan(db, root, s):
    if s['status']!='awaiting_retest': raise ValueError('No draft awaiting retest')
    current_preview(db,s)
    folder=root/f"round-{s['attempts']:02}"
    if (folder/'draft/report.tmp').exists(): raise ValueError('Incomplete draft')
    report, sha=repair.read_json(folder/'draft/report.json',100_000)
    if sha!=s['draft_sha256'] or report['status']!='repair_draft_not_tested': raise ValueError('Draft evidence changed')
    spec,_=repair.read_json(folder/'draft/specification.json',8_000_000)
    candidate=pair.preview(s['args'][0],s['args'][1],spec)
    if candidate!=report['workspace_preview']: raise ValueError('Draft specification changed')
    return spec,candidate,digest({'state':s,'candidate':candidate,'image':s['args'][5]})


def preview_retest(db,root):
    root=pair.checked_path(root)
    with exclusive(root):
        s=load(root); _,candidate,token=retest_plan(db,root,s)
        return {'candidate':candidate,'fingerprint':token,'image':s['args'][5]}


def retest(db,root,approval):
    root=pair.checked_path(root)
    with exclusive(root):
        s=load(root); spec,candidate,token=retest_plan(db,root,s)
        if token!=approval: raise ValueError('Retest approval mismatch')
        folder=root/f"round-{s['attempts']:02}"
        s['status']='retesting'; save(root,s)
        a=s['args']; dest=folder/'workspace'; out=folder/'execution'
        pair.prepare(a[0],a[1],spec,dest,candidate['fingerprint'])
        args=(a[0],a[1],spec,dest,candidate['fingerprint'],a[5])
        p=execution.execution_preview(*args)
        result=execution.execute(*args,p['fingerprint'],out)
        s['history'][-1]['execution_status']=result['status']
        s['status']='stopped'
        if result['status']=='reported_pair_complete':
            _,sha=repair.read_json(out/'report.json',100_000)
            s['args']=[a[0],a[1],spec,str(dest),candidate['fingerprint'],a[5],str(out/'report.json'),sha,*a[8:]]
            s['history'][-1]['report_sha256']=sha
            if all(result['arms'][arm]['status']=='reported_pass' for arm in ('A','B')):
                s['status']='reported_pass_not_verified'
            elif result['arms'][a[8]]['status']=='reported_fail':
                s['status']='ready' if s['attempts']<s['limit'] else 'budget_exhausted'
        save(root,s); return s


REQUEST_FIELDS = ('package','package_sha256','specification','workspace','workspace_approve',
                  'image','report','report_sha256','arm','project_id','profile_id','knowledge_id','task')


def read_request(path):
    req,_ = repair.read_json(path, 24000)
    if not isinstance(req,dict) or set(req) != set(REQUEST_FIELDS):
        raise ValueError('Invalid session request fields')
    a = [req[key] for key in REQUEST_FIELDS]
    a[2],_ = repair.read_json(a[2], 8_000_000)
    for i in (0,3,6): a[i] = str(pair.checked_path(a[i]).resolve())
    return a


def preview_start(db,args,root,limit):
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ValueError('Repair budget must be 1..3')
    root = pair.checked_path(root).resolve()
    workspace = pair.checked_path(args[3]).resolve()
    if root.exists() or root == workspace or root in workspace.parents or workspace in root.parents:
        raise ValueError('Fresh separate session directory required')
    p = repair.preview(db,*args)
    plan = {'session':str(root),'limit':limit,'repair':p,'request_fingerprint':digest(args),
            'controller_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    return {'plan':plan,'fingerprint':digest(plan),'status':'preview_only','production_ready':False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['preview-start','start','status','preview','draft','preview-retest','retest'])
    parser.add_argument('session')
    parser.add_argument('--request', help='Named JSON request with source specification path')
    parser.add_argument('--approve')
    parser.add_argument('--limit', type=int, default=3)
    parser.add_argument('--confirm-offline', action='store_true')
    a = parser.parse_args(argv)
    if not a.confirm_offline: parser.error('Stop all writers first')
    if a.action in ('start','draft','retest') and not a.approve: parser.error('Explicit approval required')
    if a.action in ('start','preview-start') and not a.request: parser.error('Request required')
    from .db import SessionLocal
    with exclusive():
        if a.action == 'status': result = inspect(a.session)
        else:
            with SessionLocal() as db:
                if a.action in ('start','preview-start'):
                    args = read_request(a.request)
                    p = preview_start(db,args,a.session,a.limit)
                    if a.action == 'preview-start': result = p
                    else:
                        if p['fingerprint'] != a.approve: raise ValueError('Start approval mismatch')
                        result = start(db,args,a.session,p['plan']['repair']['fingerprint'],a.limit)
                elif a.action == 'preview': result = preview(db,a.session)
                elif a.action == 'draft': result = asyncio.run(next_draft(db,a.session,a.approve))
                elif a.action == 'preview-retest': result = preview_retest(db,a.session)
                else: result = retest(db,a.session,a.approve)
    # Do not print raw source code or task text from persistent state.
    if a.action in ('start','draft','retest'):
        result = {k:result[k] for k in ('status','attempts','limit','history','production_ready','trusted_scoring')}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get('status') in ('attempting','retesting','stopped','budget_exhausted') else 0


if __name__ == '__main__': raise SystemExit(main())

"""Offline paired switch rehearsal. Never launches code or changes production paths.

Only the rehearsal pointer changes. All operations require stopped writers and
trusted local records; hashes are not signatures or authorization credentials.
"""
import argparse
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from .rollback import safe, fingerprint
from .upgrade import inventory, sha
from .upgrade_recovery import check_db, verify as verify_recovery
from .runtime_lock import exclusive


def read(path):
    path = safe(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('Missing or linked record')
    return json.loads(path.read_text(encoding='utf-8'))


def write_new(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, sort_keys=True, indent=2)
        f.flush()
        os.fsync(f.fileno())


def sync_dir(path):
    # POSIX directory durability; Windows power-loss durability is unverified.
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def copy_durable(source, target):
    if target.exists() or target.is_symlink() or source.stat().st_nlink != 1:
        raise ValueError('Unsafe copy path')
    shutil.copyfile(source, target)
    with target.open('r+b') as f:
        os.fsync(f.fileno())
    shutil.copymode(source, target)


def pair(code, database):
    code, database = safe(code), safe(database)
    if not database.is_file() or database.stat().st_nlink != 1:
        raise ValueError('Hardlinked database denied')
    check_db(database)
    files = inventory(code)
    if not files:
        raise ValueError('Empty code inventory')
    for name in files:
        if (code/name).stat().st_nlink != 1:
            raise ValueError('Hardlinked code denied')
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)) as db:
        version = db.execute('PRAGMA user_version').fetchone()[0]
        schema = db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name').fetchall()
    return {'code': files, 'database_sha256': sha(database), 'user_version': version,
            'schema_sha256': fingerprint(schema)}


def plan(upgrade, recovery, destination, recovery_approval):
    upgrade, recovery, destination = map(safe, (upgrade, recovery, destination))
    if destination.exists() or not destination.parent.is_dir():
        raise ValueError('Expected a new directory with existing parent')
    r = read(recovery/'recovery.json')
    verify_recovery(recovery, recovery_approval)
    p = r['plan']; u = read(upgrade/'record.json')
    if (Path(p['upgrade']) != upgrade or sha(upgrade/'record.json') != p['record_sha256'] or
            u['state'] != 'candidate_ready' or u['active_modified'] is not False or
            fingerprint(u['plan']) != u['approval'] or u['plan'] != p['old']):
        raise ValueError('Upgrade/recovery record mismatch')
    for source in (upgrade, recovery, *(Path(p['old'][k]) for k in ('current','database','package'))):
        if destination.is_relative_to(source) or source.is_relative_to(destination):
            raise ValueError('Overlapping destination')
    pairs = {'old': pair(recovery/'code', recovery/'database.db'),
             'new': pair(upgrade/'candidate', upgrade/'database.db')}
    sealed = {'candidate': pairs['new']['code'], 'database_sha256': pairs['new']['database_sha256']}
    if (u.get('prepared_artifacts') != sealed or u.get('prepared_fingerprint') !=
            fingerprint({'approval':u['approval'],'artifacts':sealed}) or
            pairs['new']['code'] != p['candidate'] or pairs['new']['database_sha256'] != p['snapshot_sha256'] or
            pairs['old']['code'] != p['old']['installed'] or pairs['old']['database_sha256'] != p['old']['database_sha256']):
        raise ValueError('Paired artifacts mismatch')
    return {'protocol':'offline-pair-rehearsal-v1', 'upgrade':str(upgrade), 'recovery':str(recovery),
            'destination':str(destination), 'recovery_approval':recovery_approval,
            'upgrade_record_sha256':sha(upgrade/'record.json'), 'recovery_record_sha256':sha(recovery/'recovery.json'),
            'pairs':pairs, 'production_modified':False}


def prepare(upgrade, recovery, destination, recovery_approval, approval):
    p = plan(upgrade, recovery, destination, recovery_approval)
    if fingerprint(p) != approval:
        raise ValueError('Preparation approval mismatch')
    root = Path(p['destination']); root.mkdir()
    write_new(root/'manifest.json', {'plan':p,'approval':approval})
    for name, src, code_name in (('old', Path(p['recovery']), 'code'), ('new', Path(p['upgrade']), 'candidate')):
        slot = root/name; slot.mkdir()
        (slot/'code').mkdir()
        for relative in p['pairs'][name]['code']:
            target = slot/'code'/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            copy_durable(safe(src/code_name/relative), target)
        copy_durable(safe(src/'database.db'), slot/'database.db')
        for directory in sorted((x for x in slot.rglob('*') if x.is_dir()), key=lambda x: len(x.parts), reverse=True):
            sync_dir(directory)
        sync_dir(slot)
        if pair(slot/'code',slot/'database.db') != p['pairs'][name]:
            raise ValueError('Copied pair mismatch')
    if (sha(Path(p['upgrade'])/'record.json') != p['upgrade_record_sha256'] or
            sha(Path(p['recovery'])/'recovery.json') != p['recovery_record_sha256'] or
            pair(Path(p['upgrade'])/'candidate',Path(p['upgrade'])/'database.db') != p['pairs']['new'] or
            pair(Path(p['recovery'])/'code',Path(p['recovery'])/'database.db') != p['pairs']['old']):
        raise ValueError('Sources changed during preparation')
    # Publish ready state only after both complete copies validate.
    write_new(root/'pointer.tmp', {'manifest':approval,'selected':'old','revision':0})
    os.replace(root/'pointer.tmp', root/'pointer.json')
    sync_dir(root)
    return status(root,approval)


def status(root, manifest_approval):
    root = safe(root); manifest = read(root/'manifest.json'); p = manifest['plan']
    if (manifest['approval'] != manifest_approval or fingerprint(p) != manifest_approval or
            p['protocol'] != 'offline-pair-rehearsal-v1' or Path(p['destination']) != root or
            p['production_modified'] is not False or set(p['pairs']) != {'old','new'}):
        raise ValueError('Manifest mismatch')
    pointer = read(root/'pointer.json')
    for name in ('old','new'):
        if pair(root/name/'code',root/name/'database.db') != p['pairs'][name]:
            raise ValueError('Rehearsal pair changed')
    if (set(pointer) != {'manifest','selected','revision'} or pointer['manifest'] != manifest_approval or
            pointer['selected'] not in ('old','new') or type(pointer['revision']) is not int or not 0 <= pointer['revision'] <= 10000):
        raise ValueError('Pointer mismatch')
    # Every committed revision must have matching intent. An unfinished next
    # intent is reported separately; never silently retry an ambiguous switch.
    for i in range(1,pointer['revision']+1):
        intent = read(root/f'intent-{i}.json')
        expected_from = 'old' if i % 2 else 'new'
        expected_to = 'new' if i % 2 else 'old'
        expected = {'manifest':manifest_approval,'from':expected_from,'to':expected_to,'revision':i}
        if intent != {'plan':expected,'approval':fingerprint(expected)}:
            raise ValueError('Switch history mismatch')
    if pointer['selected'] != ('new' if pointer['revision'] % 2 else 'old'):
        raise ValueError('Pointer history mismatch')
    pending = root/f"intent-{pointer['revision']+1}.json"
    return {**pointer,'pending_intent':pending.exists() or pending.is_symlink(),
            'code':str(root/pointer['selected']/'code'), 'database':str(root/pointer['selected']/'database.db'),
            'production_modified':False, 'compatibility_verified':False}


def preview(root, manifest_approval, target):
    s = status(root,manifest_approval)
    if s['pending_intent']:
        raise ValueError('Interrupted switch; preserve workspace for manual review')
    if s['revision'] >= 10000:
        raise ValueError('Rehearsal revision limit reached')
    if target not in ('old','new') or target == s['selected']:
        raise ValueError('Expected other pair')
    p = {'manifest':manifest_approval,'from':s['selected'],'to':target,'revision':s['revision']+1}
    return {'plan':p,'approval':fingerprint(p)}


def switch(root, manifest_approval, target, approval):
    root = safe(root)
    with exclusive(root):
        intent = preview(root,manifest_approval,target)
        if intent['approval'] != approval:
            raise ValueError('Switch approval mismatch')
        revision = intent['plan']['revision']
        write_new(root/f'intent-{revision}.json',intent)
        sync_dir(root)
        # Verify both artifacts again before the one pointer replacement.
        s = status(root,manifest_approval)
        if s['revision'] != revision-1 or s['selected'] != intent['plan']['from']:
            raise ValueError('Pointer changed during switch')
        tmp = root/f'pointer-{revision}.tmp'
        write_new(tmp,{'manifest':manifest_approval,'selected':target,'revision':revision})
        os.replace(tmp,root/'pointer.json')
        sync_dir(root)
        return status(root,manifest_approval)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['plan','prepare','status','preview','switch'])
    p.add_argument('workspace'); p.add_argument('--upgrade'); p.add_argument('--recovery')
    p.add_argument('--recovery-approval'); p.add_argument('--manifest'); p.add_argument('--target',choices=['old','new'])
    p.add_argument('--approve'); p.add_argument('--confirm-offline',action='store_true')
    a = p.parse_args()
    if not a.confirm_offline: p.error('Stop all writers first')
    if a.action in ('plan','prepare'):
        if not all((a.upgrade,a.recovery,a.recovery_approval)): p.error('Upgrade, recovery and original recovery approval required')
        args = (a.upgrade,a.recovery,a.workspace,a.recovery_approval)
        with exclusive():
            if a.action == 'plan':
                record = plan(*args); result = {'plan':record,'approval':fingerprint(record)}
            else:
                if not a.approve: p.error('Preparation approval required')
                result = prepare(*args,a.approve)
    else:
        if not a.manifest: p.error('Manifest approval required')
        if a.action in ('status','preview'):
            with exclusive(safe(a.workspace)):
                if a.action == 'status': result = status(a.workspace,a.manifest)
                else: result = preview(a.workspace,a.manifest,a.target)
        else:
            if not a.approve: p.error('Switch approval required')
            result = switch(a.workspace,a.manifest,a.target,a.approve)
    print(json.dumps(result,indent=2))

if __name__ == '__main__': main()

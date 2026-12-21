import json
import subprocess
import pytest
from app import paired_recovery as recovery, paired_execution as run
from test_paired_execution import setup

CID='b'*64

def interrupted(tmp_path, monkeypatch):
    args, token, out=setup(tmp_path)
    def crash(cmd, **kw):
        raise KeyboardInterrupt()
    monkeypatch.setattr(run,'run_bounded',crash)
    with pytest.raises(KeyboardInterrupt): run.execute(*args,token,out)
    path=out/'report.json'; record=json.loads(path.read_text()); entry=record['arms']['A']
    return path, record, entry


def fake_inspect(record, entry, calls, mismatch=False):
    def fake(cmd, **kw):
        calls.append(cmd)
        if cmd[2]=='inspect':
            values=[CID,'/'+entry['container'],record['plan']['image'], 'wrong' if mismatch else entry['recovery_marker']]
            return subprocess.CompletedProcess(cmd,0,'\n'.join(map(json.dumps,values)),'')
        return subprocess.CompletedProcess(cmd,0,'removed','')
    return fake


def test_interrupted_recovery_exact_id_and_original_unchanged(tmp_path, monkeypatch):
    path, record, entry=interrupted(tmp_path,monkeypatch); original=path.read_bytes(); calls=[]
    monkeypatch.setattr(recovery,'run_bounded',fake_inspect(record,entry,calls))
    plan=recovery.preview(path,'A'); journal=tmp_path/'recovery.jsonl'
    result=recovery.recover(path,'A',plan['fingerprint'],journal)
    assert result['status']=='removal_reported_success' and not result['trusted_scoring']
    assert calls[-1]==['docker','container','rm','-f',CID]
    assert path.read_bytes()==original
    assert [json.loads(s)['status'] for s in journal.read_text().splitlines()]==['removal_requested','removal_reported_success']
    with pytest.raises(FileExistsError): recovery.recover(path,'A',plan['fingerprint'],journal)


def test_wrong_identity_and_approval_block(tmp_path,monkeypatch):
    path,record,entry=interrupted(tmp_path,monkeypatch); calls=[]
    monkeypatch.setattr(recovery,'run_bounded',fake_inspect(record,entry,calls,True))
    with pytest.raises(ValueError,match='identity mismatch'): recovery.preview(path,'A')
    monkeypatch.setattr(recovery,'run_bounded',fake_inspect(record,entry,calls))
    with pytest.raises(ValueError,match='approval'): recovery.recover(path,'A','0'*64,tmp_path/'journal')
    assert all(c[2]=='inspect' for c in calls)


def test_legacy_and_completed_rejected(tmp_path,monkeypatch):
    path,record,entry=interrupted(tmp_path,monkeypatch)
    monkeypatch.setattr(recovery,'run_bounded',lambda *a,**k:pytest.fail('must not call docker'))
    entry.pop('recovery_marker'); path.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='legacy'): recovery.preview(path,'A')
    record['status']='reported_pair_complete'; path.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='eligible'): recovery.preview(path,'A')


def test_removal_failure_stays_unconfirmed(tmp_path,monkeypatch):
    path,record,entry=interrupted(tmp_path,monkeypatch); calls=[]
    fake=fake_inspect(record,entry,calls)
    def failed(cmd,**kw):
        if cmd[2]=='rm': raise subprocess.TimeoutExpired(cmd,10)
        return fake(cmd,**kw)
    monkeypatch.setattr(recovery,'run_bounded',failed)
    plan=recovery.preview(path,'A')
    assert recovery.recover(path,'A',plan['fingerprint'],tmp_path/'journal')['status']=='removal_unconfirmed'

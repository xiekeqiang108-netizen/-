import json
import pytest
from app import paired_cycle as cycle
from test_paired_cycle import setup


def test_status_and_budget_reset_detection(tmp_path, monkeypatch):
    root,_ = setup(tmp_path,monkeypatch)
    assert cycle.inspect(root)['next_action']=='preview'
    (root/'round-01').mkdir()
    with pytest.raises(ValueError,match='round directories'): cycle.inspect(root)


def test_invalid_state_rejected(tmp_path,monkeypatch):
    root,_ = setup(tmp_path,monkeypatch)
    s=cycle.load(root); s['attempts']=-1
    (root/'state.json').write_text(json.dumps(s))
    with pytest.raises(ValueError,match='Invalid session state'): cycle.load(root)


def test_cli_status_and_approval(tmp_path,monkeypatch,capsys):
    root,_ = setup(tmp_path,monkeypatch)
    assert cycle.main(['status',str(root),'--confirm-offline'])==0
    assert json.loads(capsys.readouterr().out)['remaining']==2
    with pytest.raises(SystemExit): cycle.main(['draft',str(root),'--confirm-offline'])
    with pytest.raises(SystemExit): cycle.main(['status',str(root)])


def test_cli_full_cycle_and_bound_start(tmp_path,monkeypatch,capsys):
    import subprocess
    from app import paired_repair as repair, paired_execution as execution
    from test_paired_repair import inputs
    args,_=inputs(tmp_path,monkeypatch)
    spec=tmp_path/'spec.json'; spec.write_text(json.dumps(args[2]))
    values=list(args); values[2]=spec
    req=tmp_path/'request.json'
    req.write_text(json.dumps(dict(zip(cycle.REQUEST_FIELDS,values)),default=str))
    root=tmp_path/'cli-cycle'
    def cmd(action,*extra):
        code=cycle.main([action,str(root),'--confirm-offline',*extra])
        return code,json.loads(capsys.readouterr().out)
    _,p=cmd('preview-start','--request',str(req),'--limit','1')
    with pytest.raises(ValueError,match='Start approval mismatch'):
        cmd('start','--request',str(req),'--limit','2','--approve',p['fingerprint'])
    assert not root.exists()
    _,s=cmd('start','--request',str(req),'--limit','1','--approve',p['fingerprint'])
    assert s['status']=='ready' and 'args' not in s
    async def fake(*a,**kw): return '{"calc.py":"def net(x,y): return x-y"}'
    monkeypatch.setattr(repair,'complete',fake)
    _,p=cmd('preview'); _,s=cmd('draft','--approve',p['fingerprint'])
    assert s['status']=='awaiting_retest'
    _,p=cmd('preview-retest')
    monkeypatch.setattr(execution,'run_bounded',lambda c,**kw: subprocess.CompletedProcess(c,0,'pass',''))
    _,s=cmd('retest','--approve',p['fingerprint'])
    assert s['status']=='reported_pass_not_verified' and not s['production_ready']
    _,s=cmd('status'); assert s['next_action']=='manual-review' and s['remaining']==0
    old=cycle.load(root); old.update(attempts=0,status='ready',history=[])
    (root/'state.json').write_text(json.dumps(old))
    with pytest.raises(ValueError,match='round directories'): cycle.inspect(root)

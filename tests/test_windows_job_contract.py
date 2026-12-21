"""Portable contract simulations, NOT Windows kernel evidence."""
import io
import sys
from types import SimpleNamespace as NS
import pytest
from scripts import windows_job as w

@pytest.mark.parametrize('assign_ok',[True,False])
def test_launch_order(monkeypatch,tmp_path,assign_ok):
    events=[]
    def create(*a):
        assert a[4] is True and a[5]==4
        assert a[-1].lpAttributeList=={'handle_list':[11,12]}
        events.append('suspended'); return 20,21,22,23
    ids=iter([11,12])
    api=NS(GetCurrentProcess=lambda:1,DuplicateHandle=lambda *a:next(ids),DUPLICATE_SAME_ACCESS=2,
           CreateProcess=create,CloseHandle=lambda h:events.append(('close',h)),
           TerminateProcess=lambda *a:events.append('terminate'),WaitForSingleObject=lambda *a:0,WAIT_OBJECT_0=0)
    monkeypatch.setitem(sys.modules,'_winapi',api)
    monkeypatch.setitem(sys.modules,'msvcrt',NS(get_osfhandle=lambda fd:fd))
    monkeypatch.setattr(w.subprocess,'STARTUPINFO',NS,raising=False)
    monkeypatch.setattr(w.subprocess,'STARTF_USESTDHANDLES',256,raising=False)
    def attach(h):
        events.append('attach')
        if not assign_ok: raise OSError('binding refused')
    job=NS(attach=attach,k=NS(ResumeThread=lambda h:events.append('resume') or 1))
    with (tmp_path/'out').open('wb') as stream:
        if assign_ok:
            assert w._launch(['python','-c','pass'],tmp_path,{},stream,job)==20
            assert events[:3]==['suspended','attach','resume']
        else:
            with pytest.raises(OSError,match='binding refused'):
                w._launch(['python','-c','pass'],tmp_path,{},stream,job)
            assert events[:3]==['suspended','attach','terminate']
            assert 'resume' not in events and ('close',20) in events
    assert all(('close',h) in events for h in (11,12,21))

@pytest.mark.parametrize('code,active,error,timeout,expected',[
    (0,0,False,False,('passed',0,True,False)),
    (0,1,False,False,('passed',0,True,True)),
    (7,0,False,False,('failed',7,True,False)),
    (0,0,True,False,('passed',0,False,False)),
    (0,2,False,True,('timeout',None,True,True)),
])
def test_cleanup_contract(monkeypatch,tmp_path,code,active,error,timeout,expected):
    events=[]
    class Job:
        def __init__(self): self.count=active
        def active(self):
            if error: raise OSError('query refused')
            return self.count
        def terminate(self): self.count=0; events.append('terminate')
        def close(self): events.append('job_close')
    api=NS(WaitForSingleObject=lambda *a:258 if timeout else 0,WAIT_OBJECT_0=0,WAIT_TIMEOUT=258,
           GetExitCodeProcess=lambda h:code,CloseHandle=lambda h:events.append('process_close'))
    monkeypatch.setitem(sys.modules,'_winapi',api)
    monkeypatch.setattr(w,'WindowsJob',Job)
    monkeypatch.setattr(w,'_launch',lambda *a:10)
    assert w.run_windows(['python'],tmp_path,{},io.BytesIO(),0 if timeout else 1)==expected
    assert ('terminate' in events)==bool(active)
    assert events[-2:]==['job_close','process_close']

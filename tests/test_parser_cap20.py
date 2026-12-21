from types import SimpleNamespace as NS
import sys
import ctypes as C
import pytest
from scripts import windows_job as w

@pytest.mark.parametrize('percent',[0,101,True,1.5])
def test_invalid_cpu(percent):
    with pytest.raises(ValueError): w.WindowsJob(cpu_percent=percent)

def test_cpu_contract(monkeypatch):
    calls=[]
    def setting(handle,kind,ptr,size):
        if kind==15:
            rate=C.cast(ptr,C.POINTER(w.CpuRate)).contents
            calls.append((rate.ControlFlags,rate.CpuRate,size))
        return 1
    monkeypatch.setattr(w,'_kernel',lambda:NS(CreateJobObjectW=lambda *a:1,SetInformationJobObject=setting,CloseHandle=lambda *a:1))
    job=w.WindowsJob(cpu_percent=10); job.close()
    assert calls==[(5,1000,8)]

def test_output_poll(monkeypatch,tmp_path):
    events=[]
    class Job:
        def __init__(self,**kw): self.count=1
        def active(self): return self.count
        def terminate(self): self.count=0; events.append('terminated')
        def close(self): pass
    monkeypatch.setattr(w,'WindowsJob',Job)
    monkeypatch.setattr(w,'_launch',lambda *a:10)
    monkeypatch.setitem(sys.modules,'_winapi',NS(WaitForSingleObject=lambda *a:258,WAIT_TIMEOUT=258,WAIT_OBJECT_0=0,CloseHandle=lambda *a:None))
    with (tmp_path/'out').open('w+b') as stream:
        stream.write(b'x'*100); stream.flush()
        assert w.run_windows(['python'],tmp_path,{},stream,1,cpu_percent=10,output_limit=64)==('output_limit',None,True,True)
    assert events==['terminated']

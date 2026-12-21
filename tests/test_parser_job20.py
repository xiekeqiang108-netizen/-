import pytest
from app.parser_gateway import run_windows_parser
from scripts import windows_job

@pytest.mark.parametrize('status,code,clean,residual,payload,error',[
 ('passed',0,True,False,b'{}',None),
 ('timeout',None,True,False,b'',TimeoutError),
 ('timeout',None,True,True,b'',TimeoutError),
 ('timeout',None,False,True,b'',RuntimeError),
 ('passed',0,False,False,b'{}',RuntimeError),
 ('passed',0,True,True,b'{}',RuntimeError),
 ('passed',0,True,False,b'x'*65537,RuntimeError),
 ('output_limit',None,True,True,b'',RuntimeError),
 ('launch_failed',None,False,False,b'',RuntimeError),
],ids=['passed','timeout-clean','timeout-residual','timeout-unclean','unclean-no-residual',
       'residual','oversized-output','output-limit','launch-failed'])
def test_parser_job(monkeypatch,status,code,clean,residual,payload,error):
    def run(command,root,env,stream,timeout,*,stdin,memory_limit,cpu_percent,output_limit):
        assert stdin.read()==b'[]'
        assert memory_limit==512*1024*1024
        assert cpu_percent==10 and output_limit==65536
        stream.write(payload)
        return status,code,clean,residual
    monkeypatch.setattr(windows_job,'run_windows',run)
    if error:
        with pytest.raises(error): run_windows_parser(['python'],'[]','.',1)
    else:
        assert run_windows_parser(['python'],'[]','.',1)=='{}'

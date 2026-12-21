import sys
from pathlib import Path
from scripts.test_supervisor import run_process, execute


def test_supervisor_exit_and_timeout(tmp_path):
    ok = run_process([sys.executable, '-c', 'print("ok")'], tmp_path, tmp_path/'ok.log', 5)
    assert ok['status']=='passed' and ok['exit_code']==0
    bad = run_process([sys.executable, '-c', 'raise SystemExit(7)'], tmp_path, tmp_path/'bad.log', 5)
    assert bad['status']=='failed' and bad['exit_code']==7
    stalled = run_process([sys.executable, '-c', 'import time; print("started", flush=True); time.sleep(20)'], tmp_path, tmp_path/'timeout.log', 3)
    assert stalled['status']=='timeout' and stalled['exit_code'] is None
    assert 'started' in (tmp_path/'timeout.log').read_text()


def test_supervisor_batches(tmp_path):
    (tmp_path/'tests').mkdir()
    (tmp_path/'tests/test_a.py').write_text('def test_a():\n    assert True\n')
    (tmp_path/'tests/test_b.py').write_text('def test_b():\n    assert False\n')
    result=execute(tmp_path,tmp_path/'evidence',timeout=15,batch_size=1)
    assert result['collected']==2 and result['passed']==1 and result['status']=='failed'
    assert [b['status'] for b in result['batches']]==['passed','failed']
    assert (tmp_path/'evidence/report.json').is_file()


def test_supervisor_rejects_mismatched_xml(tmp_path, monkeypatch):
    from scripts import test_supervisor as supervisor
    (tmp_path/'VERSION').write_text('fixture-release', encoding='utf-8')
    def fake(command, root, log, timeout):
        if '--collect-only' in command:
            log.write_text('tests/test_a.py::test_a\n1 test collected\n')
        else:
            xml = next(x.split('=', 1)[1] for x in command if x.startswith('--junitxml='))
            Path(xml).write_text('<testsuites><testsuite><testcase classname="tests.test_a" name="test_other"/></testsuite></testsuites>')
        return {'status':'passed', 'exit_code':0, 'log':log.name}
    monkeypatch.setattr(supervisor, 'run_process', fake)
    result = supervisor.execute(tmp_path, tmp_path/'evidence')
    assert result['release'] == 'fixture-release'
    assert result['status'] == 'failed' and result['passed'] == 0
    assert result['batches'][0]['status'] == 'incomplete'
    assert result['batches'][0]['passed'] == 1
    assert result['batches'][0]['verified_passed'] == 0


def test_supervisor_timeout_cleans_group_and_temp(tmp_path):
    import json
    import os
    import pytest
    import psutil
    if not (sys.platform.startswith('linux') or sys.platform == 'win32'):
        pytest.skip('Linux or Windows process cleanup verification only')
    child = 'import time; time.sleep(120)'
    program = ('import subprocess,sys,tempfile,pathlib,json,time; '
               'p=subprocess.Popen([sys.executable,"-I","-S","-c",'+repr(child)+']); '
               'd=pathlib.Path(tempfile.gettempdir()); (d/"sentinel").write_text("test"); '
               'print(json.dumps([p.pid,str(d)]),flush=True); time.sleep(120)')
    log = tmp_path/'group.log'
    result = run_process([sys.executable,'-I','-S','-c',program], tmp_path, log, 3)
    pid, directory = json.loads(log.read_text().splitlines()[0])
    assert result['status'] == 'timeout' and result['cleanup_confirmed']
    assert result['scratch_removed'] and not Path(directory).exists()
    try:
        assert psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        pass


def test_supervisor_rejects_success_with_live_group(tmp_path):
    import pytest
    if not (sys.platform.startswith('linux') or sys.platform == 'win32'):
        pytest.skip('Linux or Windows process cleanup verification only')
    program = ('import subprocess,sys; subprocess.Popen([sys.executable,"-I","-S","-c",'
               '"import time; time.sleep(120)"])')
    result = run_process([sys.executable,'-I','-S','-c',program], tmp_path, tmp_path/'live.log', 5)
    assert result['exit_code'] == 0 and result['status'] == 'unexpected_live_group'
    assert result['cleanup_confirmed'] and result['scratch_removed']

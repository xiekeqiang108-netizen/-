import subprocess, sys, os
import pytest
from app.runtime_lock import exclusive, RuntimeBusy
from app.interruption import report
from app.db import SessionLocal
from app.scheduler import Schedule

def test_lock_cross_process(tmp_path):
    code='from app.runtime_lock import exclusive; from pathlib import Path; import sys;\nwith exclusive(Path(sys.argv[1])): print("acquired")'
    with exclusive(tmp_path):
        p=subprocess.run([sys.executable,'-c',code,str(tmp_path)],capture_output=True,text=True)
        assert p.returncode!=0 and 'RuntimeBusy' in p.stderr
    assert subprocess.run([sys.executable,'-c',code,str(tmp_path)],capture_output=True).returncode==0

def test_lock_released_after_kill(tmp_path):
    code='from app.runtime_lock import exclusive; from pathlib import Path; import sys,time;\nwith exclusive(Path(sys.argv[1])): print("ready",flush=True); time.sleep(60)'
    p=subprocess.Popen([sys.executable,'-c',code,str(tmp_path)],stdout=subprocess.PIPE,text=True)
    try:
        assert p.stdout.readline().strip()=='ready'
        with pytest.raises(RuntimeBusy):
            with exclusive(tmp_path): pass
    finally:
        p.kill(); p.wait(timeout=5); p.stdout.close()
    with exclusive(tmp_path): pass

def test_interruption_report_read_only():
    from test_v20 import project_and_profile
    from app.coordinator import QueueEntry
    from app.v20_models import WorkflowRun
    project, profile = project_and_profile()
    with SessionLocal() as db:
        workflow = WorkflowRun(project_id=project['id'],title='interrupted',input_text='synthetic')
        db.add(workflow)
        db.flush()
        wid = workflow.id
        db.add(QueueEntry(workflow_id=wid,state='running'))
        db.flush()
        schedule = Schedule(workflow_id=wid,profile_id=profile,state='running')
        db.add(schedule)
        db.commit()
        try:
            assert any(x['workflow_id']==wid for x in report(db)['schedules'])
            db.refresh(schedule)
            assert schedule.state=='running'
        finally:
            db.delete(schedule)
            db.flush()
            db.delete(db.get(QueueEntry,wid))
            db.flush()
            db.delete(workflow)
            db.commit()

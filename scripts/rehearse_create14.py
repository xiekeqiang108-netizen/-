"""Offline disposable crash rehearsal. Stop all UDF processes before running."""

import subprocess, sys, tempfile, os, json, sqlite3, hashlib
from pathlib import Path

script = """
import os,sys
from sqlalchemy import event
from app import main as m
from app.db import SessionLocal
with SessionLocal() as db:
    base=m.create_project(m.ProjectIn(name='original',slug='original',description='kept'),db)
    event.listen(db, sys.argv[1], lambda session: os._exit(73))
    if sys.argv[2]=='new':
        m.create_project(m.ProjectIn(name='second',slug='second',description='added'),db)
    elif sys.argv[2]=='clone':
        m.clone_template(base['id'],db)
    else:
        m.import_project_template(dict(template_schema_version=1,project=dict(name='sample'),modules=[dict(name='mod',code='m')],tasks=[dict(code='t',title='demo',module_code='m')]),db)
"""
if not __debug__:
    raise SystemExit("Please run without Python optimization.")
if __name__ != "__main__":
    raise RuntimeError("Run as a standalone script.")
os.chdir(Path(__file__).resolve().parents[1])
for mode in ["new", "clone", "template"]:
    for phase in ["before_commit", "after_commit"]:
        with tempfile.TemporaryDirectory() as td:
            env = dict(
                {
                    k: v
                    for k, v in os.environ.items()
                    if not k.upper().startswith("UDF_")
                },
                UDF_ALLOW_CLOUD="0",
                UDF_RUNTIME_ROOT=td,
                UDF_ENABLE_SCHEDULER="0",
                UDF_OWNER_TOKEN="offline-test-" + "a" * 32,
            )

            def run(*args, code=0):
                p = subprocess.run(
                    [sys.executable, *args],
                    env=env,
                    timeout=45,
                    capture_output=True,
                    text=True,
                )
                assert p.returncode == code, (
                    p.returncode,
                    p.stderr[-500:],
                    p.stdout[-200:],
                )
                return p.stdout

            run("-c", script, phase, mode, code=73)
            assert "Startup blocked" in run("-m", "app.serve", code=2)
            op = ["-m", "app.project_recovery"]
            (plan,) = json.loads(run(*op))
            after = phase == "after_commit"
            root = Path(td)
            original = root / "projects/original/README.md"
            content = original.read_bytes()
            target = root / "projects" / plan["slug"]
            old = (target / "README.md").read_bytes()
            if after:
                (target / "README.md").unlink()
                run(*op, "--apply", plan["id"], plan["approval"], code=2)
                (plan,) = json.loads(run(*op))
            dbpath = root / "data/udf.db"
            dbbefore = hashlib.sha256(dbpath.read_bytes()).digest()
            assert plan["action"] == ("restore_missing" if after else "quarantine")
            result = json.loads(run(*op, "--apply", plan["id"], plan["approval"]))
            assert json.loads(run(*op)) == []
            assert dbbefore == hashlib.sha256(dbpath.read_bytes()).digest()
            assert content == original.read_bytes()
            assert target.exists() == after
            saved = target if after else root / ".udf-create" / (plan["id"] + ".saved")
            assert (saved / "README.md").read_bytes() == old
            db = sqlite3.connect(dbpath)
            assert db.execute("SELECT count(*) FROM projects").fetchone()[0] == 1 + int(
                after
            )
            assert db.execute("PRAGMA foreign_key_check").fetchone() is None
            if mode == "template":
                assert db.execute(
                    "select count(*) from tasks where module_id is not null"
                ).fetchone()[0] == int(after)
            db.close()
            print(mode, phase, plan["action"], result["action"], "PASS", flush=True)

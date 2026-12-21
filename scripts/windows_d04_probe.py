"""Windows-only, self-cleaning diagnostic for D04 process-tree cleanup.

This script launches only two trusted Python sleep processes. It never runs an
imported project, candidate source, Docker container, or arbitrary user command.
The diagnostic forcibly cleans any child it created after observing the
supervisor result, so the probe itself should not leave a child process behind.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.test_supervisor import run_process  # noqa: E402


VERIFIED_WINDOWS_SCOPES = {"windows_job_object"}


def same_process_alive(pid: int | None, created: float | None) -> bool:
    if not isinstance(pid, int) or not isinstance(created, (int, float)):
        return False
    try:
        proc = psutil.Process(pid)
        return abs(proc.create_time() - float(created)) < 0.05 and proc.is_running()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return False
    except psutil.AccessDenied:
        return None


def terminate_exact_process(pid: int | None, created: float | None) -> bool:
    """Terminate only the PID/creation-time pair created by this probe."""
    if same_process_alive(pid, created) is False:
        return True
    try:
        proc = psutil.Process(pid)
        if abs(proc.create_time() - float(created)) >= 0.05:
            return True
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except psutil.TimeoutExpired:
            if same_process_alive(pid, created):
                proc.kill()
                proc.wait(timeout=2.0)
        return same_process_alive(pid, created) is False
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, psutil.TimeoutExpired):
        return same_process_alive(pid, created) is False


def safe_remove_supervisor_scratch(value: str | None) -> bool:
    if not value:
        return True
    try:
        path = Path(value).resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        if path.parent != temp_root or not path.name.startswith("udf-supervised-"):
            return False
        if path.is_dir():
            shutil.rmtree(path)
        return not path.exists()
    except OSError:
        return False


def run_probe(output: Path, timeout: int = 5) -> dict:
    if os.name != "nt":
        raise RuntimeError("此诊断脚本只能在 Windows 上运行")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    probe_root = Path(tempfile.mkdtemp(prefix="udf-d04-windows-probe-")).resolve()
    pid_file = probe_root / "processes.json"
    log_file = output / "supervisor.log"

    parent_code = (
        "import json, os, pathlib, subprocess, sys, time, psutil; "
        "child=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(300)'],creationflags=subprocess.CREATE_NEW_PROCESS_GROUP); "
        "record={'root_pid':os.getpid(),'root_created':psutil.Process(os.getpid()).create_time(),"
        "'child_pid':child.pid,'child_created':psutil.Process(child.pid).create_time()}; "
        "pathlib.Path(sys.argv[1]).write_text(json.dumps(record),encoding='utf-8'); "
        "print(json.dumps(record),flush=True); time.sleep(300)"
    )
    supervisor_result = run_process(
        [sys.executable, "-I", "-c", parent_code, str(pid_file)],
        probe_root,
        log_file,
        timeout,
    )

    process_record = None
    if pid_file.is_file():
        try:
            candidate = json.loads(pid_file.read_text(encoding="utf-8"))
            if (isinstance(candidate, dict) and
                all(isinstance(candidate.get(k), int) for k in ("root_pid", "child_pid")) and
                all(isinstance(candidate.get(k), (int, float)) for k in ("root_created", "child_created"))):
                process_record = candidate
        except (OSError, ValueError, TypeError):
            process_record = None

    root_alive = same_process_alive(process_record.get("root_pid"), process_record.get("root_created")) if process_record else None
    child_alive = same_process_alive(process_record.get("child_pid"), process_record.get("child_created")) if process_record else None

    # The probe cleans only the exact processes it created, after recording whether
    # the supervisor left them alive. This cleanup is diagnostic cleanup, not a pass.
    root_cleaned = terminate_exact_process(process_record.get("root_pid"), process_record.get("root_created")) if process_record else False
    child_cleaned = terminate_exact_process(process_record.get("child_pid"), process_record.get("child_created")) if process_record else False
    probe_cleanup_confirmed = bool(process_record and root_cleaned and child_cleaned)

    scratch_before = supervisor_result.get("retained_scratch")
    scratch_removed_by_probe = safe_remove_supervisor_scratch(scratch_before) if probe_cleanup_confirmed else False
    try:
        shutil.rmtree(probe_root)
        probe_root_removed = not probe_root.exists()
    except OSError:
        probe_root_removed = False

    scope = supervisor_result.get("cleanup_scope")
    supervisor_tree_verified = (
        scope in VERIFIED_WINDOWS_SCOPES and
        supervisor_result.get("cleanup_confirmed") is True and
        supervisor_result.get("status") == "timeout" and
        supervisor_result.get("scratch_removed") is True and
        root_alive is False and child_alive is False
    )
    if process_record is None:
        conclusion = "inconclusive_process_record_missing"
    elif child_alive is True:
        conclusion = "windows_process_tree_cleanup_gap_reproduced"
    elif not supervisor_tree_verified:
        conclusion = "no_orphan_observed_but_process_tree_scope_unverified"
    else:
        conclusion = "windows_process_tree_cleanup_verified_for_probe"

    report = {
        "schema": 1,
        "purpose": "D04 Windows process-tree cleanup diagnostic only",
        "platform": sys.platform,
        "python": sys.version,
        "timeout_seconds": timeout,
        "supervisor": supervisor_result,
        "processes_after_supervisor": {
            "root_alive": root_alive,
            "child_alive": child_alive,
            "root_pid": process_record.get("root_pid") if process_record else None,
            "child_pid": process_record.get("child_pid") if process_record else None,
        },
        "diagnostic_cleanup": {
            "root_cleaned": root_cleaned,
            "child_cleaned": child_cleaned,
            "confirmed": probe_cleanup_confirmed,
            "supervisor_scratch_removed_after_observation": scratch_removed_by_probe,
            "probe_directory_removed": probe_root_removed,
        },
        "supervisor_tree_verified": supervisor_tree_verified,
        "conclusion": conclusion,
        "production_ready": False,
        "d04_closed": False,
    }
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="必须是尚不存在的新证据目录")
    parser.add_argument("--timeout", type=int, default=5)
    args = parser.parse_args()
    if not 2 <= args.timeout <= 30:
        parser.error("timeout 必须在 2 到 30 秒之间")
    try:
        report = run_probe(args.output, args.timeout)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"诊断未完成：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["supervisor_tree_verified"] and report["diagnostic_cleanup"]["confirmed"] and report["diagnostic_cleanup"]["probe_directory_removed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

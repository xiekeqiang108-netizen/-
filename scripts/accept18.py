"""Local Windows diagnostic. No project imports or network calls from this launcher."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = [
    "tests/test_test_supervisor.py",
    "tests/test_windows_job_contract.py",
    "tests/test_close35_18.py",
]


def verify(folder, codes):
    checks = {
        "commands": codes == [0, 0, 0] and all(type(c) is int for c in codes),
        "tests": False,
        "windows": False,
        "cleanup": False,
    }
    try:
        cases = ET.parse(folder / "tests.xml").findall(".//testcase")
        names = {c.get("name", "").split("[")[0] for c in cases}
        required = {
            "test_supervisor_timeout_cleans_group_and_temp",
            "test_supervisor_rejects_success_with_live_group",
            "test_cleanup_contract",
            "test_launch_order",
            "test_records_boundary",
        }
        checks["tests"] = required <= names and not any(
            c.find(k) is not None
            for c in cases
            for k in ("failure", "error", "skipped")
        )
        report = json.loads((folder / "probe/report.json").read_text(encoding="utf-8"))
        checks["windows"] = (
            report["platform"] == "win32" and report["supervisor_tree_verified"] is True
        )
        checks["cleanup"] = all(
            report["diagnostic_cleanup"][k] is True
            for k in ("confirmed", "probe_directory_removed")
        ) and all(
            report["processes_after_supervisor"][k] is False
            for k in ("root_alive", "child_alive")
        )
    except (KeyError, TypeError, ValueError, ET.ParseError, OSError):
        checks["evidence_complete"] = False
    return checks


def main():
    if (
        sys.platform != "win32"
        or sys.version_info[:2] != (3, 12)
        or struct.calcsize("P") != 8
        or sys.prefix == sys.base_prefix
    ):
        print("Requires Windows and Python 3.12 x64 in .venv")
        return 2
    folder = Path(tempfile.mkdtemp(prefix="evidence18_", dir=ROOT / "docs"))
    print("Evidence:", folder, flush=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("UDF_", "PYTHON", "PYTEST_"))
    }
    codes = []
    with tempfile.TemporaryDirectory(prefix="udf18_") as tmp:
        env.update(
            UDF_RUNTIME_ROOT=tmp,
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTHONUTF8="1",
            PIP_DISABLE_PIP_VERSION_CHECK="1",
        )
        for label, args in [
            ("dependencies", ["-m", "pip", "check"]),
            (
                "tests",
                [
                    "-m",
                    "pytest",
                    "-q",
                    "--junitxml=" + str(folder / "tests.xml"),
                    *TESTS,
                ],
            ),
            (
                "probe",
                ["scripts/windows_d04_probe.py", "--output", str(folder / "probe")],
            ),
        ]:
            print(label, flush=True)
            with (folder / (label + ".log")).open("wb") as log:
                code = subprocess.run(
                    [sys.executable, *args],
                    cwd=ROOT,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                ).returncode
            codes.append(code)
            if code:
                break
    checks = verify(folder, codes)
    ok = all(checks.values())
    summary = dict(
        build=json.loads((ROOT / "BUILD_INFO.json").read_text(encoding="utf-8"))[
            "build"
        ],
        python=sys.version.split()[0],
        exit_codes=codes,
        checks=checks,
        diagnostic_passed=ok,
        production_ready=False,
        d04_closed=False,
    )
    (folder / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print("Diagnostic passed only" if ok else "Incomplete or failed", checks)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

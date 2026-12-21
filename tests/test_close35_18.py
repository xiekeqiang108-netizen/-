import ast
import json
from pathlib import Path
import pytest
from scripts.accept18 import verify


def test_records_boundary():
    root = Path(__file__).resolve().parents[1] / "app" / "udf25"
    for name in ("repair_records", "iteration_history", "snapshot_records"):
        imports = {
            n.module
            for n in ast.walk(
                ast.parse((root / (name + ".py")).read_text(encoding="utf-8"))
            )
            if isinstance(n, ast.ImportFrom)
        }
        assert not imports.intersection(
            {"iteration", "local_repair_model", "remediation_control", "router"}
        )
    from app.udf25 import (
        iteration,
        iteration_history,
        local_repair_model,
        repair_records,
    )

    assert iteration.history_for is iteration_history.history_for
    assert iteration.IterationChain is iteration_history.IterationChain
    assert local_repair_model.ModelAttempt is repair_records.ModelAttempt
    assert local_repair_model.load is repair_records.load


@pytest.mark.parametrize(
    "fault",
    ["ok", "exit", "missing", "linux", "alive", "skip", "partial", "broken", "cleanup"],
)
def test_acceptance_evidence(tmp_path, fault):
    codes = [0, 0, int(fault == "exit")]
    names = [
        "test_supervisor_timeout_cleans_group_and_temp",
        "test_supervisor_rejects_success_with_live_group",
        "test_cleanup_contract",
        "test_launch_order",
        "test_records_boundary",
    ]
    if fault == "partial":
        names.pop()
    xml = "".join(f'<testcase name="{n}"/>' for n in names)
    if fault == "skip":
        xml += "<testcase><skipped/></testcase>"
    (tmp_path / "tests.xml").write_text("<testsuite>" + xml + "</testsuite>")
    (tmp_path / "probe").mkdir()
    data = dict(
        platform="linux" if fault == "linux" else "win32",
        supervisor_tree_verified=True,
        processes_after_supervisor=dict(root_alive=False, child_alive=fault == "alive"),
        diagnostic_cleanup=dict(
            confirmed=fault != "cleanup", probe_directory_removed=True
        ),
    )
    if fault != "missing":
        (tmp_path / "probe/report.json").write_text(
            "{" if fault == "broken" else json.dumps(data)
        )
    assert all(verify(tmp_path, codes).values()) == (fault == "ok")

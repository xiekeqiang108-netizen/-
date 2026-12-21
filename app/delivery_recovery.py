"""Offline recovery of a single approved UDF delivery. Never replace the shared DB."""

import argparse
import json
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .db_migration import check
from .git_workspace import clean, git
from .path_guard import project_path, read_single_file
from .project_recovery import encode, guard, sync, write
from .quality import digest, manifest
from .runtime_lock import exclusive
from .startup_preflight import runtime_root, safe_path
from .version_checkpoint import create, rehearse, sha


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def base(root):
    return safe_path(root / ".udf-delivery")


def marker(root):
    return safe_path(base(root) / "pending.json")


def ready(root):
    guard(root)
    require(
        not marker(root).exists(),
        "Unresolved delivery. Inspect pending operation first.",
    )


def database(root):
    path = safe_path(root / "data" / "udf.db")
    require(path.is_file() and path.stat().st_nlink == 1, "Invalid database")
    for suffix in ("-wal", "-shm", "-journal"):
        f = safe_path(Path(str(path) + suffix))
        require(
            not f.exists() or (f.is_file() and f.stat().st_nlink == 1),
            "Invalid database sidecar",
        )
    return path


@contextmanager
def connect(path, writable=False):
    mode = "rw" if writable else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
        check(db)
        yield db
        if writable:
            check(db)
            db.commit()


def identity(db, pid, proposal):
    row = db.execute(
        "SELECT p.slug,e.status,e.patch_text FROM projects p JOIN execution_proposals e "
        "ON e.project_id=p.id WHERE p.id=? AND e.id=? AND p.status != ? AND NOT EXISTS "
        "(SELECT 1 FROM imported_baselines_r19 WHERE project_id=p.id)",
        (pid, proposal, "import_review"),
    ).fetchone()
    require(row, "Ordinary project and matching proposal required")
    return row[0], row[1], digest(row[2])


def point(root, ident):
    require(re.fullmatch("[0-9a-f]{32}", ident), "Invalid recovery point")
    return safe_path(base(root) / ident)


def seal(path):
    names = ["checkpoint.json", "code.bundle", "database.db"]
    require(
        sorted(x.name for x in path.iterdir()) == sorted(names),
        "Unexpected checkpoint contents",
    )
    for name in names:
        f = safe_path(path / name)
        require(f.is_file() and f.stat().st_nlink == 1, "Linked checkpoint file")
    return digest({name: sha(path / name) for name in names})


def syntax(folder, inventory):
    count = 0
    for name in inventory:
        if name.lower().endswith(".py"):
            compile(read_single_file(folder / name), name, "exec", dont_inherit=True)
            count += 1
    return count


def verify_point(root, rec, *, check_python=False):
    path = point(root, rec["id"])
    require(seal(path) == rec["seal"], "Checkpoint changed")
    with TemporaryDirectory(dir=base(root)) as tmp:
        dest = Path(tmp) / "candidate"
        result = rehearse(path, dest)
        inventory = manifest(dest / "code")
        require(
            result["commit"] == rec["head"] and digest(inventory) == rec["source"],
            "Code mismatch",
        )
        with connect(dest / "database.db") as db:
            require(
                identity(db, rec["project"], rec["proposal"])
                == (rec["slug"], rec["status"], rec["patch"]),
                "Database mismatch",
            )
        require(seal(path) == rec["seal"], "Checkpoint changed during verification")
        if check_python:
            syntax(dest / "code", inventory)
        return inventory


def start(root, pid, proposal, target, rollback_of=None, fingerprint=None):
    ready(root)
    with connect(database(root)) as db:
        slug, status, patch = identity(db, pid, proposal)
    require(
        status == ("delivered" if rollback_of else "approved_for_manual_merge"),
        "Proposal state changed",
    )
    folder = project_path(root, slug)
    head = clean(folder)
    source = digest(manifest(folder))
    if rollback_of:
        require(
            head == rollback_of["after"]
            and source == rollback_of["target"]
            and patch == rollback_of["patch"]
            and slug == rollback_of["slug"],
            "Rollback no longer current",
        )
    ident = uuid4().hex
    dest = point(root, ident)
    create(folder, database(root), dest)
    rec = {
        "id": ident,
        "project": pid,
        "proposal": proposal,
        "slug": slug,
        "status": status,
        "patch": patch,
        "head": head,
        "source": source,
        "target": target,
        "seal": seal(dest),
        "rollback_of": rollback_of["id"] if rollback_of else None,
        "fingerprint": fingerprint,
    }
    verify_point(root, rec)
    require(
        clean(folder) == head and digest(manifest(folder)) == source,
        "Workspace changed",
    )
    for f in dest.iterdir():
        with f.open("r+b") as stream:
            import os

            os.fsync(stream.fileno())
    sync(dest)
    tmp = base(root) / (ident + ".tmp")
    write(tmp, encode(rec))
    tmp.rename(marker(root))
    sync(base(root))
    sync(root)
    return rec


def read_pending(root):
    data = read_single_file(marker(root), 16385)
    rec = json.loads(data)
    require(len(data) <= 16384 and data == encode(rec), "Invalid pending operation")
    verify_point(root, rec)
    return rec


def receipt(db, proposal, action):
    row = db.execute(
        "SELECT detail FROM audit_logs WHERE action=? AND target=? ORDER BY id DESC LIMIT 1",
        (action, str(proposal)),
    ).fetchone()
    require(row, "No matching delivery receipt")
    return json.loads(row[0])


def view(root, rec):
    folder = project_path(root, rec["slug"])
    head = clean(folder)
    inventory = manifest(folder)
    current = digest(inventory)
    rollback = bool(rec["rollback_of"])
    status = "rolled_back" if rollback else "delivered"
    action = "delivery.rolled_back" if rollback else "v25.delivered"
    with connect(database(root)) as db:
        slug, state, patch = identity(db, rec["project"], rec["proposal"])
        require(slug == rec["slug"] and patch == rec["patch"], "Proposal changed")
        if head == rec["head"]:
            require(
                current == rec["source"] and state == rec["status"],
                "Original state mismatch",
            )
            return {"step": "cancel_unapplied", "head": head}
        require(
            git(folder, "rev-list", "--parents", "-n", "1", head).split()
            == [head, rec["head"]]
            and current == rec["target"],
            "Unexpected commit or content",
        )
        if rollback:
            original = receipt(db, rec["proposal"], "v25.delivered")
            require(
                original["id"] == rec["rollback_of"]
                and original["after"] == rec["head"]
                and original["source"] == current
                and git(folder, "rev-parse", "HEAD^{tree}")
                == git(folder, "rev-parse", original["head"] + "^{tree}"),
                "Original tree mismatch",
            )
        if state == status:
            saved = receipt(db, rec["proposal"], action)
            require(
                saved["after"] == head and all(saved[k] == v for k, v in rec.items()),
                "Receipt mismatch",
            )
            step = "verified"
        else:
            require(state == rec["status"], "Conflicting proposal state")
            step = "commit_metadata"
    return {
        "step": step,
        "head": head,
        "action": action,
        "status": status,
        "python_checked": syntax(folder, inventory) if rollback else 0,
    }


def finish(root, rec, expected, extra=None):
    require(
        read_pending(root) == rec and view(root, rec) == expected, "Operation changed"
    )
    if expected["step"] == "commit_metadata":
        with connect(database(root), True) as db:
            require(
                identity(db, rec["project"], rec["proposal"])
                == (rec["slug"], rec["status"], rec["patch"]),
                "Proposal changed",
            )
            updated = db.execute(
                "UPDATE execution_proposals SET status=? WHERE project_id=? AND id=? AND status=?",
                (expected["status"], rec["project"], rec["proposal"], rec["status"]),
            )
            require(updated.rowcount == 1, "Proposal update failed")
            detail = dict(extra or {})
            detail.update(rec)
            detail.update(
                after=expected["head"], python_checked=expected["python_checked"]
            )
            db.execute(
                "INSERT INTO audit_logs(action,target,detail,created_at) VALUES(?,?,?,?)",
                (
                    expected["action"],
                    str(rec["proposal"]),
                    json.dumps(detail),
                    datetime.now(UTC).replace(tzinfo=None).isoformat(" "),
                ),
            )
    after = view(root, rec)
    require(
        after["step"] in ("verified", "cancel_unapplied")
        and after["head"] == expected["head"],
        "Final verification failed",
    )
    path = marker(root)
    path.rename(base(root) / (rec["id"] + "." + after["step"] + ".json"))
    sync(base(root))
    return after


def history(root, pid):
    with connect(database(root)) as db:
        rows = db.execute(
            "SELECT detail FROM audit_logs WHERE action IN ('v25.delivered','delivery.rolled_back') ORDER BY id DESC"
        )
        result = []
        for (data,) in rows:
            rec = json.loads(data)
            if rec.get("project") == pid and "seal" in rec:
                result.append(
                    {
                        k: rec[k]
                        for k in ("id", "proposal", "head", "after", "rollback_of")
                    }
                )
        return result


def preview(root, pid, proposal, image=None):
    if image is not None:
        require(
            re.fullmatch("sha256:[0-9a-f]{64}", image),
            "Pinned local test image required",
        )
    ready(root)
    with connect(database(root)) as db:
        slug, state, patch = identity(db, pid, proposal)
        rec = receipt(db, proposal, "v25.delivered")
    require(
        state == "delivered"
        and rec.get("project") == pid
        and rec["proposal"] == proposal
        and rec["slug"] == slug
        and rec["patch"] == patch,
        "Delivery not current",
    )
    folder = project_path(root, slug)
    require(
        clean(folder) == rec["after"]
        and git(folder, "rev-parse", "HEAD^") == rec["head"],
        "Not latest delivery",
    )
    live = manifest(folder)
    require(digest(live) == rec["target"], "Workspace changed")
    old = verify_point(root, rec, check_python=True)
    changed = sorted(k for k in old if old[k] != live.get(k))
    added = sorted(set(live) - set(old))
    require(changed or added, "Empty rollback")
    plan = {
        "test_image": image,
        "project": pid,
        "proposal": proposal,
        "point": rec["id"],
        "restore": changed,
        "remove_added": added,
        "tip": rec["after"],
        "restore_tree_from": rec["head"],
        "proposal_status": "rolled_back",
    }
    return rec, dict(plan, approval=digest([rec, plan]))


def run_tests(root, rec, image):
    from .docker_runner import cleanup_test_container, docker_test_command, run_bounded

    folder = project_path(root, rec["slug"])
    inventory = manifest(folder)
    require(digest(inventory) == rec["target"], "Project changed after rollback")
    with TemporaryDirectory(dir=base(root)) as temp:
        stage = Path(temp)
        for name in inventory:
            dest = stage / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            write(dest, read_single_file(folder / name))
        require(manifest(stage) == inventory, "Test workspace changed")
        command = docker_test_command(stage, image)
        command.insert(3, "--pull=never")
        try:
            result = run_bounded(command, cwd=stage, timeout=120)
        except Exception:  # noqa: BLE001 -- preserve unknown runner outcome and clean up the named container
            return {"state": "unknown", "cleanup": cleanup_test_container(command)}
        return {
            "state": "exit_zero" if result.returncode == 0 else "nonzero",
            "exit_code": result.returncode,
        }


def rollback(root, pid, proposal, approval, image=None):
    old, plan = preview(root, pid, proposal, image)
    require(approval == plan["approval"], "Approval mismatch")
    rec = start(root, pid, proposal, old["source"], old, approval)
    folder = project_path(root, rec["slug"])
    git(folder, "revert", "--no-edit", old["after"])
    state = view(root, rec)
    require(state["step"] == "commit_metadata", "Unexpected rollback state")
    verified = finish(root, rec, state)
    verified["tests"] = {"state": "not_requested"}
    if image:
        report = base(root) / (rec["id"] + ".tests.json")
        write(
            report,
            encode({"image": image, "head": verified["head"], "state": "started"}),
        )
        try:
            outcome = run_tests(root, rec, image)
        except (ValueError, OSError):
            outcome = {"state": "unknown"}
        verified["tests"] = dict(image=image, **outcome)
        write(base(root) / (rec["id"] + ".result.json"), encode(verified))
        sync(base(root))
    return verified


def resume(root, approval=None):
    rec = read_pending(root)
    state = view(root, rec)
    token = digest([rec, state])
    if not approval:
        return dict(
            project=rec["project"],
            proposal=rec["proposal"],
            point=rec["id"],
            rollback_of=rec["rollback_of"],
            approval=token,
            **state,
        )
    require(token == approval, "Recovery approval mismatch")
    return finish(root, rec, state)


def main():
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--history", type=int)
    group.add_argument("--rollback", type=int, nargs=2, metavar=("PROJECT", "PROPOSAL"))
    group.add_argument("--pending", action="store_true")
    p.add_argument("--approve")
    p.add_argument("--test-image")
    args = p.parse_args()
    if args.test_image and not args.rollback:
        p.error("Use --test-image only with --rollback")
    try:
        root = safe_path(runtime_root())
        with exclusive(root):
            guard(root)
            if args.pending:
                result = resume(root, args.approve)
            elif args.rollback:
                result = (
                    rollback(root, *args.rollback, args.approve, args.test_image)
                    if args.approve
                    else preview(root, *args.rollback, args.test_image)[1]
                )
            else:
                result = history(root, args.history)
            print(json.dumps(result, indent=2))
            if (
                args.test_image
                and args.approve
                and result["tests"]["state"] != "exit_zero"
            ):
                return 3
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        sqlite3.Error,
        SyntaxError,
        subprocess.SubprocessError,
    ) as exc:
        print(
            "Stopped:",
            type(exc).__name__,
            "Keep runtime, database, repository and recovery points for review.",
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

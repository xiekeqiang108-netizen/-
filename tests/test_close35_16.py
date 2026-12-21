import json
import stat
import zipfile

import pytest
from local_http import TestClient
from test_project_inspection import archive
from test_v20 import client

from app import batch_review as review
from app.main import app
from app.project_inspection import inspect_archive

URL = "/api/project-inspection/batch-review"
HEADERS = {"Content-Type": "application/zip"}


def codes(result):
    return [x["code"] for x in result["tasks"]]


def test_big_cross_batch():
    raw = archive(
        [("a.py", "import z"), ("z.py", "import a")]
        + [(f"m{i}.py", f"a={i}") for i in range(2100)]
    )
    with pytest.raises(ValueError):
        inspect_archive(raw)
    report = review.inspect(raw)
    assert report["analyzed"] == 2102 and len(report["batches"]) == 22
    assert report["local_edges"] == 2 and codes(report).count("cycle") == 1
    assert report["tasks"][0]["related"] == ["z.py"]


def test_python_relative_and_typescript():
    raw = archive(
        [
            ("pkg/a.py", "from . import b"),
            ("pkg/b.py", "from .a import call"),
            ("src/left.ts", "import {x} from './right'"),
            ("src/right.ts", "export {y} from './left'"),
        ]
    )
    d = review.inspect(raw)
    assert codes(d).count("cycle") == 2 and d["local_edges"] == 4
    assert d == review.inspect(raw)


def test_sql_cross_batch():
    raw = archive(
        [
            (
                "a.sql",
                "CREATE TABLE orders(id INT PRIMARY KEY, item INT REFERENCES products(id));",
            ),
            ("zz.sql", "CREATE TABLE products (id INTEGER, PRIMARY KEY (id));"),
        ]
        + [(f"g{i}.go", "package main") for i in range(108)]
    )
    d = review.inspect(raw)
    assert (
        d["sql_tables"] == 2 and d["sql_references"] == 1 and d["inventory_only"] == 108
    )
    assert len(d["batches"]) == 2 and codes(d) == ["tests"]


def test_sql_rules():
    raw = archive(
        [
            (
                "schema.sql",
                """-- CREATE TABLE not_real (id int);
    CREATE TABLE "base" (id INT PRIMARY KEY,amount DECIMAL(8,2));
    CREATE TABLE child (a INT REFERENCES base(other), b INT REFERENCES absent(id));
    INSERT INTO child VALUES ('CREATE TABLE ignored (id INT)', 'unused');
    CREATE TABLE child(id INT PRIMARY KEY); ALTER TABLE child ADD test INT;""",
            )
        ]
    )
    d = review.inspect(raw)
    assert d["sql_tables"] == 2 and d["sql_references"] == 2
    assert {
        "missing_table",
        "missing_column",
        "no_key",
        "duplicate_table",
        "sql_partial",
    } <= set(codes(d))
    assert all(x["line"] == 3 for x in d["tasks"] if x["code"].startswith("missing"))


def test_no_code_or_sql_execution(tmp_path):
    target = tmp_path / "never"
    raw = archive(
        [
            ("a.py", f'open({str(target)!r},"w").write("hello")'),
            ("b.sql", f"VACUUM INTO '{target}';"),
            ("main.js", "password='private-value-111111'"),
            (".env", "secret-value"),
            ("data/a.js", "customer"),
            ("test_app.py", "def broken("),
        ]
    )
    result = review.inspect(raw)
    assert not target.exists() and result["skipped_total"] == 3
    assert {"parse", "credential"} <= set(codes(result))
    for text in ["private-value-111111", "secret-value", "customer", str(target)]:
        assert text not in json.dumps(result)
    assert not result["test_evidence"] and not result["execution_allowed"]


def test_inventory_and_duplicate():
    d = review.inspect(
        archive(
            [
                ("a.java", "x" * 120),
                ("b.java", "x" * 120),
                ("a.cs", "\n" * 801),
                ("t.rs", "fn main(){}"),
                ("t.php", "<?php"),
                ("abc_test.go", "package abc"),
            ]
        )
    )
    assert d["inventory_only"] == 6 and d["tests_named"] == 1
    assert set(codes(d)) == {"large", "duplicate"}
    assert all(
        x["retest"] and x["suggestion"] and not x["execution_allowed"]
        for x in d["tasks"]
    )


@pytest.mark.parametrize(
    "names",
    [
        ["../outside.py"],
        ["A.py", "a.py"],
        ["a", "a/x.py"],
        ["x/CON.py"],
        ["X/a.py", "x/b.py"],
    ],
)
def test_invalid_names(names):
    with pytest.raises(ValueError):
        review.inspect(archive([(n, "pass") for n in names]))


def test_link():
    link = zipfile.ZipInfo("item.py")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError):
        review.inspect(archive([(link, "unsafe")]))


@pytest.mark.parametrize("limit", ["TOTAL", "ENTRIES", "ARCHIVE"])
def test_input_limit(limit, monkeypatch):
    monkeypatch.setattr(review, limit, 1)
    with pytest.raises(ValueError):
        review.inspect(archive([("a.py", "pass"), ("b.py", "pass")]))


def test_partial_and_long():
    r = review.inspect(
        archive(
            [
                ("a.py", b"\xff"),
                ("b.py", b"a\x00"),
                ("c.py", "a" * 512001),
                ("latest.py", "pass"),
            ]
        )
    )
    assert r["skipped_total"] == 3 and set(codes(r)) == {"coverage", "tests"}


def test_cap_keeps_priority(monkeypatch):
    monkeypatch.setattr(review, "LIMIT", 2)
    d = review.inspect(
        archive(
            [(f"a{i}.py", "def broken(") for i in range(4)]
            + [("z.py", 'password="abcdefghijk"')]
        )
    )
    assert (
        d["task_total"] == 6
        and len(d["tasks"]) == 2
        and d["tasks"][0]["priority"] == "P0"
    )


def test_chain_without_recursion():
    graph = {str(i): {str(i + 1)} for i in range(3999)}
    graph["3999"] = {"0"}
    assert len(next(review.components(graph))) == 4000


def test_owner_api(monkeypatch):
    raw = archive([("app.py", "pass")])
    assert TestClient(app).post(URL, content=raw, headers=HEADERS).status_code == 401
    assert client.post(URL, content=raw).status_code == 415
    assert client.post(URL, content=b"bad", headers=HEADERS).status_code == 400
    with review.legacy._slot:
        assert client.post(URL, content=raw, headers=HEADERS).status_code == 409
    r = client.post(URL, content=raw, headers=HEADERS)
    assert (
        r.status_code == 200
        and r.json()["read"] == 1
        and "no-store" in r.headers["cache-control"]
    )
    monkeypatch.setattr(review, "ARCHIVE", 2)
    assert client.post(URL, content=raw, headers=HEADERS).status_code == 413
    assert not review.legacy._slot.locked()

"""Optional development check. Run python -m scripts.compare_graph18 [previous_root]."""

import ast
import json
import random
import sys
import tempfile
import os
from pathlib import Path


def internal(root):
    files = {
        p.stem: p for p in (root / "app/udf25").glob("*.py") if p.stem != "__init__"
    }
    graph = {k: set() for k in files}
    for k, p in files.items():
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8-sig"))):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                targets = [n.module] if n.module else [a.name for a in n.names]
                graph[k].update(t for t in targets if t in files and t != k)
    return graph


def run():
    import networkx as nx
    from app.batch_review import components

    def check(g):
        expected = sorted(
            sorted(c)
            for c in nx.strongly_connected_components(nx.DiGraph(g))
            if len(c) > 1
        )
        if sorted(components(g)) != expected:
            raise ValueError("component mismatch")
        return dict(
            modules=len(g),
            edges=sum(map(len, g.values())),
            groups=expected,
            incoming={
                t: sorted(k for k, v in g.items() if t in v)
                for t in ("local_repair_model", "iteration", "primary_workspace")
                if t in g
            },
        )

    out = {"networkx": nx.__version__, "current": check(internal(Path.cwd()))}
    if len(sys.argv) > 1:
        out["previous"] = check(internal(Path(sys.argv[1])))
    rng = random.Random(18)
    for _ in range(100):
        nodes = range(rng.randrange(1, 80))
        check({i: {j for j in nodes if rng.random() < 0.045} for i in nodes})
    out["synthetic_matches"] = 100
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(UDF_RUNTIME_ROOT=d, UDF_ENABLE_SCHEDULER="0")
        run()

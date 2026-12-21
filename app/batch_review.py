"""Read-only static review. Never extract members, load project modules or execute SQL."""

import ast
import hashlib
import io
import posixpath
import re
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import project_inspection as legacy
from .project_graph import summarize
from . import deep_review20
from .outbound_policy import CREDENTIAL_PATTERNS

router = APIRouter(prefix="/api/project-inspection")
ARCHIVE = 40_000_000
TOTAL = 80_000_000
MAX_SOURCE = 512_000
ENTRIES = 6000
BATCH = 100
LIMIT = 500
LANG = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".sql": "SQL",
    ".java": "Java",
    ".go": "Go",
    ".cs": "C#",
    ".rs": "Rust",
    ".php": "PHP",
    ".cpp": "C++",
    ".c": "C",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".swift": "Swift",
    ".vue": "Vue",
    ".html": "HTML",
    ".css": "CSS",
}
WEB = {".js", ".jsx", ".mjs", ".ts", ".tsx", ".cjs", ".mts", ".cts"}
RULES = {
    "credential": (
        "P0",
        "疑似凭据，已停止分析此文件",
        "核查并移除敏感值，必要时轮换凭据。",
        "清理历史副本后再扫描，确认不再命中。",
    ),
    "parse": (
        "P1",
        "Python 语法解析失败",
        "核对语法和目标 Python 版本。",
        "使用目标解释器复核并重新扫描。",
    ),
    "indirect_cycle": (
        "P2",
        "完整引用图存在环，直接顶层导入未复现",
        "检查函数内、条件分支和延迟导入。先确认是否会在实际入口触发。",
        "单独启动相关入口，覆盖延迟加载分支并复核初始化顺序。",
    ),
    "cycle": (
        "P1",
        "模块存在循环引用线索",
        "检查相互导入，提取共享接口或下移依赖。",
        "分别从各入口启动并复查引用环。",
    ),
    "missing_table": (
        "P1",
        "未找到外键目标表",
        "检查目标表是否位于其他迁移、库或模式。",
        "在空测试库按顺序迁移并检查外键。",
    ),
    "missing_column": (
        "P1",
        "未找到外键目标列",
        "核对目标表列名及后续迁移。",
        "在测试库验证合法与非法关联写入。",
    ),
    "duplicate_table": (
        "P2",
        "同名建表语句",
        "核对迁移顺序、模式和测试夹具。",
        "从空库和旧库分别演练迁移。",
    ),
    "no_key": (
        "P2",
        "未识别主键声明",
        "确认是否需要唯一行标识，检查后续迁移。",
        "验证重复写入和更新定位。",
    ),
    "duplicate": (
        "P2",
        "文件内容完全相同",
        "检查重复维护风险，保留有意的样例或副本。",
        "复核引用并运行受影响模块测试。",
    ),
    "large": (
        "P2",
        "文件超过 800 行",
        "按职责检查是否适合拆分。",
        "对比拆分前后接口和测试结果。",
    ),
    "tests": (
        "P2",
        "未发现常见自动化测试文件名",
        "确认测试位置并补充关键业务和异常路径用例。",
        "实际运行测试并保存结果。",
    ),
    "sql_partial": (
        "P2",
        "部分 SQL 语句无法按简单建表规则解析",
        "检查方言、模式名和追加约束。",
        "使用目标数据库的迁移工具另行验证。",
    ),
    "coverage": (
        "P2",
        "存在未覆盖的源码或依赖",
        "检查跳过清单及扫描上限，按模块拆分。",
        "核对各模块扫描范围，补查跨包引用。",
    ),
}


def components(graph):
    """Iterative Kosaraju traversal, linear in retained vertices and edges."""
    reverse = {k: set() for k in graph}
    for source, targets in graph.items():
        for target in targets:
            reverse[target].add(source)
    seen = set()
    order = []
    for start in graph:
        if start in seen:
            continue
        stack = [(start, False)]
        while stack:
            node, done = stack.pop()
            if done:
                order.append(node)
            elif node not in seen:
                seen.add(node)
                stack.append((node, True))
                stack.extend((v, False) for v in graph[node] if v not in seen)
    seen.clear()
    for start in reversed(order):
        if start in seen:
            continue
        group = []
        stack = [start]
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                group.append(node)
                stack.extend(reverse[node])
        if len(group) > 1:
            yield sorted(group)


# Deliberately limited DDL grammar. Omit string literals and comments before matching.
LEX = re.compile(
    r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"[^"]*"|`[^`]*`|\[[^\]]*\]|[a-zA-Z_][\w$]*|[^\s]""",
    re.DOTALL,
)
NAME = re.compile(r"[a-z_][\w$]*")


def ddl(text, path, tables, refs, add):
    tokens = []
    for m in LEX.finditer(text):
        value = m.group()
        if value.startswith(("--", "/*", "'")):
            continue
        if value[0] in '"`[':
            value = value[1:-1]
        tokens.append((value.casefold(), m.start()))
        if len(tokens) > 40000:
            add("sql_partial", path)
            return
    words = [v for v, _ in tokens]
    i = 0
    while i < len(words):
        if words[i : i + 2] == ["alter", "table"]:
            add("sql_partial", path)
        if words[i : i + 2] != ["create", "table"]:
            i += 1
            continue
        line = text.count("\n", 0, tokens[i][1]) + 1
        i += 2
        if words[i : i + 3] == ["if", "not", "exists"]:
            i += 3
        if i + 1 >= len(words) or not NAME.fullmatch(words[i]) or words[i + 1] != "(":
            add("sql_partial", path, line)
            continue
        table = words[i]
        i += 2
        start = i
        depth = 1
        columns = set()
        primary = False
        while i < len(words) and depth:
            word = words[i]
            if depth == 1:
                if (
                    i == start
                    and NAME.fullmatch(word)
                    and word
                    not in {"primary", "foreign", "constraint", "unique", "check"}
                ):
                    columns.add(word)
                if word == ",":
                    start = i + 1
                if words[i : i + 2] == ["primary", "key"]:
                    primary = True
                if word == "references" and i + 1 < len(words):
                    if words[i + 2 : i + 3] == ["."] or not NAME.fullmatch(
                        words[i + 1]
                    ):
                        add("sql_partial", path, line)
                    else:
                        column = (
                            words[i + 3]
                            if words[i + 2 : i + 3] == ["("] and i + 3 < len(words)
                            else None
                        )
                        refs.append((path, line, words[i + 1], column))
            depth += int(word == "(") - int(word == ")")
            i += 1
        if depth or not columns:
            add("sql_partial", path, line)
            continue
        if table in tables:
            add("duplicate_table", path, line)
        tables.setdefault(table, set()).update(columns)
        if not primary:
            add("no_key", path, line)


IMPORT = re.compile(
    r"""^\s*(?:import\s*(?:[^'";]{0,250}?\s+from\s*)?|export\s+[^'";]{0,250}?\s+from\s+|(?:const|let|var)\s+\w+\s*=\s*require\s*\(\s*)['"](\.{1,2}/[^'"\n]{1,256})['"]"""
)


def python_refs(text, path, *, direct=False):
    package = path[:-3].split("/")[:-1]
    tree=ast.parse(text)
    for node in (tree.body if direct else ast.walk(tree)):
        if isinstance(node, ast.Import):
            for item in node.names:
                yield item.name.replace(".", "/")
        elif isinstance(node, ast.ImportFrom):
            if node.level > len(package):
                continue
            parent = package[: len(package) - node.level + 1] if node.level else []
            base = "/".join(
                parent + ((node.module or "").split(".") if node.module else [])
            )
            if base:
                yield base
            for alias in node.names:
                yield "/".join(filter(None, [base, alias.name]))


def inspect(raw, *, import_cache=None, enhanced=False):
    inputs=[]
    input_size=0
    if not 0 < len(raw) <= ARCHIVE:
        raise ValueError
    coverage = {}
    languages = Counter()
    skips = Counter()
    skipped = []
    tasks = []
    counts = Counter()
    first = {}
    refs = []
    tables = {}
    graph = {}
    modules = defaultdict(set)
    batches = []
    tests = read = analyzed = inventory = 0
    edges = 0
    truncated = False

    def add(code, path=None, line=None, related=(), peer_line=None):
        if code == "sql_partial":
            coverage[path] = "partial"
        level, title, fix, retest = (RULES if code in RULES else deep_review20.RULES)[code]
        counts[level] += 1
        if counts[level] <= LIMIT:
            tasks.append(
                {
                    "priority": level,
                    "code": code,
                    "title": title,
                    "path": path,
                    "line": line,
                    "related": list(related[:20]),
                    "related_count": len(related),
                    **({"peer_line":peer_line} if peer_line is not None else {}),
                    "suggestion": fix,
                    "retest": retest,
                    "status": "needs_review",
                    "execution_allowed": False,
                }
            )

    def skip(path, reason):
        skips[reason] += 1
        if len(skipped) < LIMIT:
            skipped.append({"path": path, "reason": reason})

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries = z.infolist()
        if (
            not entries
            or len(entries) > ENTRIES
            or sum(i.file_size for i in entries) > TOTAL
        ):
            raise ValueError
        legacy.validate_members(entries)
        candidates = []
        for info in sorted(entries, key=lambda item: item.filename):
            if info.is_dir():
                continue
            path = info.filename
            parts = path.split("/")
            suffix = PurePosixPath(path).suffix.lower()
            if any(legacy.SECRET_NAMES.search(p) for p in parts):
                skip(path, "敏感名称")
            elif any(
                p.casefold() in legacy.SKIP_DIRS | {"vendor", "target", "out", ".next"}
                for p in parts[:-1]
            ):
                skip(path, "排除目录")
            elif suffix not in LANG:
                skip(path, "其他类型")
            elif info.file_size > MAX_SOURCE:
                skip(path, "单文件过大")
            elif info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                skip(path, "压缩算法不支持")
            else:
                candidates.append((info, suffix))
                if suffix == ".py":
                    module = path[:-3].removesuffix("/__init__")
                    modules[module].add(path)
                    if module.startswith("src/"):
                        modules[module[4:]].add(path)
        if not candidates:
            raise ValueError
        included = {i.filename for i, _ in candidates}
        roots = {info.filename.split("/")[0] for info, _ in candidates}
        if len(roots) == 1:
            prefix = next(iter(roots)) + "/"
            for key, paths in list(modules.items()):
                if key.startswith(prefix):
                    short = key[len(prefix) :]
                    modules[short].update(paths)
                    if short.startswith("src/"):
                        modules[short[4:]].update(paths)
        for start in range(0, len(candidates), BATCH):
            batch = candidates[start : start + BATCH]
            size = 0
            for info, suffix in batch:
                path = info.filename
                with z.open(info) as f:
                    data = f.read(MAX_SOURCE + 1)
                if len(data) != info.file_size:
                    raise ValueError
                size += len(data)
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    skip(path, "非 UTF-8")
                    continue
                if "\x00" in text:
                    skip(path, "二进制内容")
                    continue
                if any(p.search(text) for p in CREDENTIAL_PATTERNS):
                    skip(path, "疑似凭据")
                    add("credential", path)
                    continue
                coverage[path] = "basic"
                languages[LANG[suffix]] += 1
                read += 1
                name = posixpath.basename(path).lower()
                if (
                    name.startswith("test_")
                    or re.search(r"(?:_test|\.test|\.spec|^tests?)\.\w+$", name)
                    or re.search(r"Tests?\.\w+$", path)
                ):
                    tests += 1
                if len(data) >= 100:
                    key = hashlib.sha256(data).hexdigest()
                    if key in first:
                        add("duplicate", path, related=[first[key]])
                    else:
                        first[key] = path
                if text.count("\n") + int(not text.endswith("\n")) > 800:
                    add("large", path)
                if suffix == ".sql":
                    if len(refs) + len(tables) > 10000 or len(text) > 150000:
                        add("sql_partial", path)
                    else:
                        coverage[path] = "sql"
                        ddl(text, path, tables, refs, add)
                    analyzed += 1
                elif suffix == ".py" or suffix in WEB:
                    graph[path] = set()
                    if enhanced and len(inputs)<1000 and input_size+len(data)<=12000000:
                        inputs.append((path,text))
                        input_size+=len(data)
                    if truncated:
                        inventory += 1
                        continue
                    try:
                        if suffix == ".py":
                            imports = (python_refs(text, path) if import_cache is None else
                                       import_cache.refs(data, text, path, python_refs))
                        else:
                            imports = (
                                m[1]
                                for row in text.splitlines()
                                if (m := IMPORT.match(row[:1024]))
                            )
                        for ref in imports:
                            edges += 1
                            if edges > 40000:
                                truncated = True
                                break
                            if suffix == ".py":
                                matches = modules.get(ref, set())
                            else:
                                stem = posixpath.normpath(
                                    posixpath.join(posixpath.dirname(path), ref)
                                )
                                matches = (
                                    {stem}
                                    | {stem + x for x in WEB}
                                    | {stem + "/index" + x for x in WEB}
                                ) & included
                            if len(matches) == 1:
                                target = next(iter(matches))
                                if target != path:
                                    graph[path].add(target)
                        coverage[path] = "partial" if truncated else "imports"
                        analyzed += 1
                    except (
                        SyntaxError,
                        ValueError,
                        RecursionError,
                        UnicodeError,
                    ) as err:
                        add("parse", path, getattr(err, "lineno", None))
                        inventory += 1
                else:
                    inventory += 1
            batches.append({"files": len(batch), "bytes": size})
    deep = deep_review20.enrich(inputs,graph,add,WEB) if enhanced else None
    if deep:
        truncated |= deep['partial']
        if deep['partial']:
            for path,state in deep['coverage'].items():
                if state!='ok':
                    coverage[path]='partial'
    nodes = set(graph)
    for targets in graph.values():
        targets.intersection_update(nodes)
    scanned=dict(inputs)
    for group in sorted(components(graph)):
        code="cycle"
        if enhanced and all(p.endswith('.py') and p in scanned and coverage[p]=='imports' for p in group):
            top={p:set() for p in group}
            for path in group:
                for ref in python_refs(scanned[path],path,direct=True):
                    candidates=modules.get(ref,())
                    if len(candidates)==1:
                        target=next(iter(candidates))
                        if target in top and target in graph[path]:
                            top[path].add(target)
            if not any(components(top)):
                code="indirect_cycle"
        add(code, group[0], related=group[1:])
    for path, line, table, column in refs:
        if table not in tables:
            add("missing_table", path, line)
        elif column and column not in tables[table]:
            add("missing_column", path, line)
    if read and not tests:
        add("tests")
    if truncated or skips["单文件过大"] or skips["非 UTF-8"] or skips["压缩算法不支持"]:
        add("coverage")
    dependents=Counter(target for targets in graph.values() for target in targets)
    if enhanced:
        for task in tasks:
            task['dependents']=dependents[task['path']]
    tasks.sort(key=lambda x: (x['priority'],-x.get('dependents',0),x['path'] or '',x['line'] or 0,x['code']))
    return {
        "schema": 1,
        "coverage": coverage,
        "ruleset": "deep-20k" if enhanced else "batch-16",
        **({"deep":deep} if enhanced else {}),
        "archive_sha256": hashlib.sha256(raw).hexdigest(),
        "batches": batches,
        "languages": dict(languages),
        "read": read,
        "analyzed": analyzed,
        "inventory_only": inventory,
        "tests_named": tests,
        "sql_tables": len(tables),
        "sql_references": len(refs),
        "local_edges": sum(map(len, graph.values())),
        "dependency_index": summarize(graph, coverage),
        "graph_partial": truncated,
        "skips": dict(skips),
        "skipped": skipped,
        "skipped_total": sum(skips.values()),
        "priorities": dict(counts),
        "tasks": tasks[:LIMIT],
        "task_total": sum(counts.values()),
        "production_ready": False,
        "execution_allowed": False,
        "test_evidence": False,
        "mode": "read_only",
        "limits": [
            "仅静态线索，未运行项目、数据库或测试。",
            *(["深度检查最多 1000 个 Python、JS 或 TS 文件，共 12 MB。语法树和相对路径仅作线索，不解析所有构建配置。",
               "同优先级按直接引用文件数排序。函数体比较保留空格及注释，仅统一换行。"] if enhanced else []),
            "仅 Python 和部分 JS/TS 相对导入参与依赖检查。SQL 仅识别部分简单建表语句和引用。",
            "其他语言只统计文件、重复内容及常见测试命名。文件名可能包含业务信息，外发前请复核。",
            "文件名清单与整改清单各最多展示 500 条，关联路径最多 20 条。",
        ],
    }


@router.post("/batch-review")
async def review(request: Request, enhanced: bool=False):
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/zip"
    ):
        raise HTTPException(415, "请选择源码 ZIP")
    if not legacy._slot.acquire(blocking=False):
        raise HTTPException(409, "已有扫描运行中")
    try:
        buf = bytearray()
        async for chunk in request.stream():
            if len(buf) + len(chunk) > ARCHIVE:
                raise HTTPException(413, "分批检查限 40 MB")
            buf.extend(chunk)
        try:
            result = await run_in_threadpool(inspect, buf, enhanced=enhanced)
        except (
            ValueError,
            RuntimeError,
            EOFError,
            OSError,
            NotImplementedError,
            zipfile.BadZipFile,
            zlib.error,
        ):
            raise HTTPException(
                400, "请检查 ZIP 的路径、内容、格式和大小限制。"
            ) from None
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    finally:
        legacy._slot.release()

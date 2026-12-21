"""Bounded, read-only static import graph for registered source snapshots."""
import ast
import io
import zipfile
from collections import defaultdict
from fastapi import APIRouter, HTTPException
from starlette.responses import JSONResponse
from .project_import import read_baseline, digest, canonical
from .project_inspection import MAX_FILE, MAX_PYTHON, MAX_PY_BYTES, _slot
from .impact import module_name

router = APIRouter(prefix='/api/project-inspection')
MAX_IMPORTS = 10000


def analyze(snapshot, selected):
    paths = sorted(p for p in selected if p.endswith('.py'))
    if len(paths) > MAX_PYTHON:
        raise ValueError('Python file limit')
    modules = defaultdict(set)
    trees, errors, edges, unresolved, ambiguous = {}, [], set(), set(), set()
    total = count = 0
    with zipfile.ZipFile(io.BytesIO(snapshot)) as z:
        for p in paths:
            with z.open(p) as f:
                raw = f.read(MAX_FILE + 1)
            total += len(raw)
            if len(raw) > MAX_FILE or total > MAX_PY_BYTES or digest(raw) != selected[p]:
                raise ValueError('Source integrity or size limit')
            # Treat root and conventional src layout as possible import roots.
            for alias in {module_name(p), module_name(p[4:]) if p.startswith('src/') else module_name(p)}:
                if alias:
                    modules[alias].add(p)
            try:
                trees[p] = ast.parse(raw)
            except (SyntaxError, ValueError, UnicodeError, RecursionError):
                errors.append(p)
    def resolve(name, path, line):
        matches = modules.get(name, set())
        if len(matches) > 1:
            ambiguous.add((path,line,name))
        elif matches:
            target = next(iter(matches))
            if target != path:
                edges.add((path,target,line))
        return bool(matches)
    for p, tree in trees.items():
        own = module_name(p[4:] if p.startswith('src/') else p).split('.')
        package = own if p.endswith('/__init__.py') else own[:-1]
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import,ast.ImportFrom)):
                continue
            count += len(node.names)
            if count > MAX_IMPORTS:
                raise ValueError('Import reference limit')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if not resolve(alias.name,p,node.lineno):
                        unresolved.add((p,node.lineno,alias.name))
            else:
                if node.level:
                    if node.level > len(package):
                        unresolved.add((p,node.lineno,'.'*node.level+(node.module or '')))
                        continue
                    base = '.'.join(package[:len(package)-node.level+1]+([node.module] if node.module else []))
                else:
                    base = node.module or ''
                found = resolve(base,p,node.lineno)
                for alias in node.names:
                    found = resolve('.'.join(filter(None,[base,alias.name])),p,node.lineno) or found
                if not found:
                    unresolved.add((p,node.lineno,base))
    graph = {p:set() for p in paths}
    incoming = {p:set() for p in paths}
    for source,target,line in edges:
        graph[source].add(target); incoming[target].add(source)
    # Bounded reachability, groups of mutually reachable vertices (SCCs).
    reach = {}
    for p in paths:
        seen=set(); pending=list(graph[p])
        while pending:
            q=pending.pop()
            if q not in seen:
                seen.add(q);pending.extend(graph[q]-seen)
        reach[p]=seen
    cycles=set()
    for p in paths:
        group=tuple(sorted(q for q in reach[p] if p in reach[q]))
        if len(group)>1:
            cycles.add(group)
    return {'python_files':len(paths),'parsed_files':len(trees),'parse_errors':errors,
            'edges':[{'source':s,'target':t,'line':l} for s,t,l in sorted(edges)],
            'cycle_groups':[list(g) for g in sorted(cycles)],
            'no_static_incoming':[p for p in paths if not incoming[p] and p not in errors],
            'unresolved_imports':[{'path':p,'line':l,'name':n} for p,l,n in sorted(unresolved)],
            'ambiguous_imports':[{'path':p,'line':l,'name':n} for p,l,n in sorted(ambiguous)],
            'module_counts':[{'path':p,'incoming':len(incoming[p]),'outgoing':len(graph[p])} for p in paths],
            'limitations':['仅筛选后的 Python 源码；根目录和 src 为候选导入根，其他布局可能漏检。','未解析导入可能是标准库、第三方依赖、动态模块或被排除文件，不代表缺失依赖。','无静态入边不代表未使用：入口、插件、测试及动态调用可能正常。','循环组是静态关系，不代表运行时错误；不分析函数调用、UI 或真实业务覆盖。'],
            'execution_allowed':False,'test_evidence':False}


def build_report(project_id:int):
    if not _slot.acquire(blocking=False):
        raise HTTPException(409,'已有项目检查正在进行')
    try:
        baseline,snapshot=read_baseline(project_id)
        try:
            result=analyze(snapshot,baseline['plan']['selected_sha256'])
        except (ValueError,OSError,KeyError,zipfile.BadZipFile,RecursionError):
            raise HTTPException(409,'架构索引不可用或超过限制') from None
        result.update(project_id=project_id,baseline_fingerprint=baseline['approval_fingerprint'],schema=1)
        result['report_fingerprint']=digest(canonical(result).encode())
        return result
    finally:
        _slot.release()


@router.get('/projects/{project_id}/architecture')
def architecture(project_id:int):
    return JSONResponse(build_report(project_id),headers={'Cache-Control':'no-store'})

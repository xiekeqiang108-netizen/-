"""R11C: static integration hints and owner-approved handoff to existing import review.
Never imports or executes candidate code. A handoff is not an acceptance or release.
"""
import ast
import io
import inspect
import json
import sys
import zipfile
from collections import defaultdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, Text, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base, SessionLocal
from ..models import AuditLog, Project
from .. import project_import as pi, project_inspection as inspection
from ..import_architecture import analyze
from ..impact import module_name
from . import new_project_draft as nd, modular_generation as mg
from .workspace import inventory, sha

router = APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/integration')
ACTION = 'new_project.integration_handoff_r11c'

class Handoff(Base):
    __tablename__ = 'new_project_handoff_r11c'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    interview_id: Mapped[int] = mapped_column(ForeignKey('interviews_v33.id'), primary_key=True)
    imported_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), unique=True)
    record: Mapped[str] = mapped_column(Text)

class Target(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=2,max_length=160)
    slug: str = Field(min_length=2,max_length=160)

class Confirm(Target):
    fingerprint: nd.Hash
    confirmed: bool = Field(strict=True)


def simple_signature(node):
    if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) or node.decorator_list:
        return None
    a=node.args; P=inspect.Parameter; params=[]; positional=a.posonlyargs+a.args
    for i,v in enumerate(positional):
        params.append(P(v.arg,P.POSITIONAL_ONLY if i<len(a.posonlyargs) else P.POSITIONAL_OR_KEYWORD,
                        default=P.empty if i<len(positional)-len(a.defaults) else None))
    if a.vararg: params.append(P(a.vararg.arg,P.VAR_POSITIONAL))
    for v,d in zip(a.kwonlyargs,a.kw_defaults):
        params.append(P(v.arg,P.KEYWORD_ONLY,default=P.empty if d is None else None))
    if a.kwarg: params.append(P(a.kwarg.arg,P.VAR_KEYWORD))
    return inspect.Signature(params)


def static_report(raw, plan=None):
    hashes=inventory(raw)
    graph=analyze(raw,hashes)
    hints=[]
    def hint(code,path,line=None,**extra):
        if len(hints)>=500: raise ValueError('too many integration hints')
        hints.append(dict(code=code,path=path,line=line,**extra))
    owner={p:m['id'] for m in (plan or {}).get('modules',[]) for p in m['paths']}
    deps={m['id']:set(m['depends_on']) for m in (plan or {}).get('modules',[])}
    for e in graph['edges']:
        a,b=owner.get(e['source']),owner.get(e['target'])
        if a and b and a!=b and b not in deps[a]:
            hint('UNDECLARED_MODULE_EDGE',e['source'],e['line'],target=e['target'],module=a,dependency=b)
    for g in graph['cycle_groups']:
        hint('STATIC_CYCLE_REVIEW',g[0],members=g)
    for e in graph['ambiguous_imports']:
        hint('AMBIGUOUS_IMPORT_REVIEW',e['path'],e['line'],name=e['name'])
    modules=defaultdict(set); trees={}; names={}; dynamic=set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for p in sorted(hashes):
            if not p.endswith('.py'): continue
            for alias in {module_name(p),module_name(p[4:]) if p.startswith('src/') else module_name(p)}:
                if alias: modules[alias].add(p)
            try: tree=ast.parse(z.read(p))
            except (SyntaxError,ValueError,UnicodeError,RecursionError):
                hint("PYTHON_PARSE_REVIEW",p); continue
            trees[p]=tree
            # All lexical bindings are collected as possible exports; this intentionally
            # overapproximates conditional definitions. No user module is imported.
            bound=set()
            for n in ast.walk(tree):
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                    bound.add(n.name)
                    if n.name=='__getattr__': dynamic.add(p)
                elif isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store): bound.add(n.id)
                elif isinstance(n,ast.Import): bound.update(a.asname or a.name.split('.')[0] for a in n.names)
                elif isinstance(n,ast.ImportFrom):
                    if any(a.name=='*' for a in n.names): dynamic.add(p)
                    bound.update(a.asname or a.name for a in n.names)
            names[p]=bound
        roots={m.split('.')[0] for m in modules}
        external=[]
        for e in graph['unresolved_imports']:
            name=e['name']; root=name.split('.')[0]
            if name.startswith('.') or root in roots:
                hint('POSSIBLE_MISSING_LOCAL_MODULE',e['path'],e['line'],name=name)
            elif root not in sys.stdlib_module_names:
                external.append(e)
        for p,tree in trees.items():
            # Inspect imports of explicitly named symbols from unambiguous local modules.
            own=module_name(p[4:] if p.startswith('src/') else p).split('.')
            package=own if p.endswith('/__init__.py') else own[:-1]
            for n in ast.walk(tree):
                if not isinstance(n,ast.ImportFrom): continue
                if n.level:
                    if n.level>len(package): continue
                    base='.'.join(package[:len(package)-n.level+1]+([n.module] if n.module else []))
                else: base=n.module or ''
                matches=modules.get(base,set())
                if len(matches)!=1: continue
                target=next(iter(matches))
                if target in dynamic or target not in names: continue
                for a in n.names:
                    if a.name=='*' or a.name in names[target] or base+'.'+a.name in modules: continue
                    hint('POSSIBLE_MISSING_EXPORT',p,n.lineno,target=target,name=a.name)
        # Only simple, direct top-level calls through a unique absolute from-import.
        # Do not interpret decorators, methods, star expansion or dynamic call paths.
        for p,tree in trees.items():
            aliases=defaultdict(list)
            for n in tree.body:
                if isinstance(n,ast.ImportFrom) and not n.level and n.module and len(modules.get(n.module,set()))==1:
                    target=next(iter(modules[n.module]))
                    if target in dynamic or target not in trees: continue
                    for a in n.names:
                        defs=[x for x in trees[target].body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name==a.name]
                        if len(defs)==1:
                            sig=simple_signature(defs[0])
                            if sig is not None: aliases[a.asname or a.name].append((target,a.name,sig))
            rebound={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del))}
            rebound.update(n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)))
            for n in tree.body:
                c=n.value if isinstance(n,(ast.Expr,ast.Assign,ast.AnnAssign)) else None
                if not isinstance(c,ast.Call) or not isinstance(c.func,ast.Name) or c.func.id in rebound or len(aliases[c.func.id])!=1: continue
                if any(isinstance(a,ast.Starred) for a in c.args) or any(k.arg is None for k in c.keywords): continue
                target,name,sig=aliases[c.func.id][0]
                try: sig.bind(*([None]*len(c.args)),**{k.arg:None for k in c.keywords})
                except TypeError: hint('POSSIBLE_CALL_SIGNATURE_MISMATCH',p,c.lineno,target=target,name=name)
        report=dict(schema='r11c-integration-v1',revision=sha(raw),file_sha256=hashes,
                    module_plan=nd.digest(plan) if plan else None,python_files=graph['python_files'],
                    edges=graph['edges'],findings=hints,external_imports_to_review=external,
                    static_only=True,execution_allowed=False,test_evidence=False,production_ready=False,
                    limitations=['静态线索不是已确认缺陷。动态导入、条件定义、名称重绑定、命名空间包可能漏检或误报。',
                    '第三方导入名不一定等于安装包名；仅检查有限的直接函数参数形状；未验证依赖安装、SQL、返回值或业务行为。',
                    '报告无发现不代表通过业务验收。'])
    report['fingerprint']=nd.digest(report)
    return report


def source(db,pid,iid,saved_only=False):
    row,_=nd.requirement(db,pid,iid)
    previous=nd.existing(db,pid,iid)
    fr=mg.frozen(db,pid,iid)
    plan=fr[0] if fr else None
    if previous:
        if previous[0].requirement_hash!=row.fingerprint: raise ValueError("requirement changed")
        return previous[0].snapshot,plan,row.fingerprint,True
    if saved_only: raise ValueError('先保存候选')
    draft,_,_=mg.assembled(db,pid,iid)
    payload,_=nd.context(db,pid,iid,draft['paths'])
    raw,_=nd.make_candidate(payload,nd.Draft.model_validate(draft))
    return raw,plan,row.fingerprint,False


def existing(db,pid,iid,raw,requirement):
    row=db.get(Handoff,(pid,iid))
    audits=db.scalars(select(AuditLog.detail).where(AuditLog.action==ACTION,AuditLog.target==f'{pid}:{iid}')).all()
    if not row:
        if audits: raise ValueError('handoff history missing')
        return None
    d=json.loads(row.record); target=db.get(Project,row.imported_id); baseline=db.get(pi.ImportedBaseline,row.imported_id)
    if not target or not baseline or audits!=[nd.digest(d)] or row.record!=pi.canonical(d): raise ValueError('handoff history invalid')
    p=json.loads(baseline.plan_json)
    if (d['source_project_id']!=pid or d['interview_id']!=iid or d['requirement_hash']!=requirement or d['source_revision']!=sha(raw)
        or d['imported_project_id']!=row.imported_id or d['import_fingerprint']!=baseline.fingerprint or nd.digest(p)!=baseline.fingerprint
        or p['name']!=target.name or p['slug']!=target.slug or p['selected_sha256']!=inventory(raw)
        or d['integration_fingerprint']!=p['integration_review']['fingerprint']
        or p['snapshot_sha256']!=sha(baseline.snapshot) or inventory(baseline.snapshot)!=p['selected_sha256']):
        raise ValueError('handoff source/target mismatch')
    return d


def handoff(pid,iid,body=None,commit=False):
    if not inspection._slot.acquire(blocking=False): raise HTTPException(409,'已有项目检查正在进行')
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            raw,module_plan,req,_=source(db,pid,iid,True)
            prior=existing(db,pid,iid,raw,req)
            if body is None: return {'handoff':prior,'execution_allowed':False,'production_ready':False}
            if prior: raise ValueError('已移交，不允许重复')
            plan,fp,snapshot=pi.prepare(raw,body.name,body.slug)
            # Existing import inspection can exclude paths (e.g. SQL). Never silently
            # transfer a partial project as if it were the same candidate.
            if plan['excluded_paths'] or plan['selected_sha256']!=inventory(raw):
                raise HTTPException(409,'原导入检查会排除文件；禁止不完整移交。请下载候选并人工审查。')
            # Import the new fixed hints as review-only ledger entries. Existing issue
            # registration/review/task approval remains mandatory. The full report is
            # bound to the imported baseline, not independently editable.
            report=static_report(raw,module_plan)
            actionable={'UNDECLARED_MODULE_EDGE','POSSIBLE_MISSING_LOCAL_MODULE','POSSIBLE_MISSING_EXPORT','POSSIBLE_CALL_SIGNATURE_MISMATCH'}
            plan['integration_review']=report
            for finding in report['findings']:
                if finding['code'] in actionable:
                    item={k:finding[k] for k in ('code','path','line')}
                    if item not in plan['report']['findings']: plan['report']['findings'].append(item)
            fp=nd.digest(plan)
            pi._available(db,plan)
            proposal=dict(source_project_id=pid,interview_id=iid,requirement_hash=req,source_revision=sha(raw),
                          import_fingerprint=fp,integration_fingerprint=report['fingerprint'],name=body.name,slug=body.slug,mode='inspection_only',execution_allowed=False,production_ready=False)
            approval=nd.digest(proposal)
            if not commit: return {'proposal':proposal,'fingerprint':approval,'import_plan':plan}
            if not body.confirmed or body.fingerprint!=approval: raise ValueError('审批变化')
            project=Project(name=body.name,slug=body.slug,status='import_review',description='R11C 新建软件候选只读整改副本；不允许直接执行或交付。')
            db.add(project);db.flush()
            db.add(pi.ImportedBaseline(project_id=project.id,plan_json=pi.canonical(plan),fingerprint=fp,snapshot=snapshot))
            db.add(AuditLog(action='project.import_review',target=body.slug,detail=fp))
            record={**proposal,'imported_project_id':project.id}
            db.add(Handoff(project_id=pid,interview_id=iid,imported_id=project.id,record=pi.canonical(record)))
            db.add(AuditLog(action=ACTION,target=f'{pid}:{iid}',detail=nd.digest(record)))
            db.commit()
            return {'handoff':record,'execution_allowed':False,'production_ready':False}
    except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile,RecursionError,IntegrityError,OSError):
        raise HTTPException(409,'候选、移交历史或审批校验失败') from None
    finally: inspection._slot.release()

@router.get('/static')
def review(pid:int,iid:int):
    if not inspection._slot.acquire(blocking=False): raise HTTPException(409,'已有项目检查正在进行')
    try:
        with SessionLocal() as db:
            db.execute(text('BEGIN'))
            raw,plan,req,saved=source(db,pid,iid)
            report=static_report(raw,plan)
            # Rebind analysis to the exact current requirement/project and saved state.
            report.pop('fingerprint')
            report.update(project_id=pid,interview_id=iid,requirement_hash=req,saved=saved)
            report['fingerprint']=nd.digest(report)
            return report
    except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile,RecursionError,OSError):
        raise HTTPException(409,'当前候选尚未完整或静态检查不可用') from None
    finally: inspection._slot.release()

@router.get('/handoff')
def status(pid:int,iid:int): return handoff(pid,iid)
@router.post('/handoff/preview')
def preview(pid:int,iid:int,body:Target): return handoff(pid,iid,body)
@router.post('/handoff/confirm')
def confirm(pid:int,iid:int,body:Confirm): return handoff(pid,iid,body,True)

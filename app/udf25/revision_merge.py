"""R11D: owner-approved append-only review merges from the R11C handoff.
No candidate execution, production acceptance, automatic conflict resolution or rollback.
"""
import io
import json
import zipfile
from typing import Literal
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ForeignKey, Integer, LargeBinary, Text, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base, SessionLocal
from ..models import AuditLog
from ..project_import import canonical
from ..import_tasks import sources, list_tasks_in_session
from . import new_project_draft as nd, integration_review as ir, independent_acceptance as ia
from .snapshot_records import PrimarySnapshot, validate
from .iteration_history import history_for
from .remediation_control import active_epoch, no_unresolved, state
from .repair_records import ModelAttempt
from .route_guards import _legacy_guard
from .workspace import inventory, sha

router = APIRouter(prefix='/api/v91/projects/{pid}/new-project-draft/{iid}/revisions')
ACTION = 'new_project.review_merge_r11d'
MAX_REVISIONS = 20
FLAGS = dict(execution_allowed=False, acceptance_allowed=False, delivery_allowed=False,
             independent_business_verified=False, production_ready=False, closed=False)

class Revision(Base):
    __tablename__ = 'new_project_revision_r11d'
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    interview_id: Mapped[int] = mapped_column(ForeignKey('interviews_v33.id'), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    record: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[bytes] = mapped_column(LargeBinary)

class Merge(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    issue: nd.Hash
    parent_revision: nd.Hash
    repair_revision: nd.Hash

class Confirm(Merge):
    fingerprint: nd.Hash
    confirmed: Literal[True]


def source_files(blob):
    hashes = inventory(blob)
    nd.scope(list(hashes))
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {p:z.read(p).decode('utf-8') for p in hashes}


def combine(original, parent, reference, repair):
    """File-level three-way merge, replacement only; no overlapping modifications."""
    orig, cur, ref, fix = map(source_files, (original,parent,reference,repair))
    if any(set(x)!=set(orig) for x in (cur,ref,fix)):
        raise ValueError('不允许新增或删除冻结规划文件')
    changed = sorted(p for p in ref if ref[p]!=fix[p])
    if not changed: raise ValueError('没有新的文件修改')
    conflicts = [p for p in changed if cur[p]!=ref[p]]
    if conflicts: raise HTTPException(409, '文件冲突，禁止自动覆盖：'+', '.join(conflicts))
    cur.update({p:fix[p] for p in changed})
    paths=sorted(cur)
    raw, hashes=nd.make_candidate({'paths':paths},nd.Draft(paths=paths,context_fingerprint='0'*64,
                         files=[nd.Source(path=p,content=cur[p]) for p in paths]))
    return raw, hashes, changed


def passed_static(results):
    return all(r['outcome']=='pass' for r in results if r['kind']!='business_test')


def historical_source(db, target, entry, baseline):
    issue,binding,revision=entry['issue'],entry['binding'],entry['repair_revision']
    row=db.get(PrimarySnapshot,(target,issue,binding,revision)); validate(row,sha(baseline))
    _,links,_=history_for(db,target,issue,binding,sha(baseline))
    if links and revision not in {links[0]['parent'],*(x['revision'] for x in links)}:
        raise ValueError('历史整改候选不在当前保存的迭代链内')
    epoch=state(db,target,issue)['epoch']
    plan=ia.load_plan(db,target,issue,binding,sha(baseline))
    records=ia.load_results(db,target,issue,binding,sha(baseline),plan,baseline,epoch)
    match=[r for r in records if r['fingerprint']==entry['static_evidence'] and r['revision']==revision and r['epoch']==entry['control_epoch']]
    if not plan or ia.digest(plan)!=entry['static_plan'] or len(match)!=1 or not passed_static(match[0]['candidate_results']):
        raise ValueError('历史静态证据异常')
    return row.snapshot,plan


def history(db,pid,iid,original,baseline,handoff):
    rows=db.scalars(select(Revision).where(Revision.project_id==pid,Revision.interview_id==iid).order_by(Revision.sequence)).all()
    trails=db.scalars(select(AuditLog.detail).where(AuditLog.action==ACTION,AuditLog.target==f'{pid}:{iid}').order_by(AuditLog.id)).all()
    if len(rows)!=len(trails) or len(rows)>MAX_REVISIONS: raise ValueError('版本链历史缺失')
    head=original; entries=[]; previous={}; plans={}; seen={sha(original)}
    target=handoff['imported_project_id']
    for seq,(row,audit) in enumerate(zip(rows,trails),1):
        d=json.loads(row.record)
        if (row.sequence!=seq or row.record!=canonical(d) or audit!=nd.digest(d) or d['sequence']!=seq
            or d['project_id']!=pid or d['interview_id']!=iid or d['handoff']!=nd.digest(handoff)
            or d['parent_revision']!=sha(head) or d['revision'] in seen): raise ValueError('版本链指纹异常')
        fix,plan=historical_source(db,target,d,baseline)
        prior=previous.get(d['issue']); ref=prior[1] if prior else baseline
        if (prior and d['binding']!=prior[0]['binding']) or d['reference_revision']!=sha(ref): raise ValueError('整改来源版本链异常')
        merged,hashes,changed=combine(original,head,ref,fix)
        if merged!=row.snapshot or sha(merged)!=d['revision'] or hashes!=d['files'] or changed!=d['changed_paths']:
            raise ValueError('累计候选完整性异常')
        previous[d['issue']]=(d,fix);plans[d['issue']]=plan
        if any(not passed_static(ia.static_checks(merged,p['cases'],inventory(baseline))) for p in plans.values()):
            raise ValueError('累计版本静态条件异常')
        head=merged;entries.append(d);seen.add(d['revision'])
    return head,entries,previous,plans,rows


def operate(pid,iid,mode,req=None,revision=None):
    try:
        _legacy_guard()
        # Existing import readers use separate sessions; obtain their snapshot before write lock.
        with SessionLocal() as db:
            raw,_,rh,_=ir.source(db,pid,iid,True)
            handoff=ir.existing(db,pid,iid,raw,rh)
            if not handoff: raise ValueError('请先移交独立整改项目')
        target=handoff['imported_project_id'];src=sources(target)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            original,plan,rh,_=ir.source(db,pid,iid,True)
            h=ir.existing(db,pid,iid,original,rh)
            if h!=handoff or inventory(src[1])!=inventory(original): raise ValueError('移交基线已改变')
            tasks=list_tasks_in_session(db,target,src)['tasks']
            head,entries,previous,plans,rows=history(db,pid,iid,original,src[1],h)
            if mode=='status':
                choices=[]
                for t in tasks:
                    if not t['current']: continue
                    issue=t['plan']['issue']['issue_id']
                    binding,baseline=ia.current_task(db,target,issue,src)
                    snap=ia.current_snapshot(db,target,issue,binding,baseline)
                    ctrl=state(db,target,issue)
                    choices.append(dict(issue=issue,code=t['plan']['issue']['code'],repair_revision=snap.revision if snap else None,
                                        paused=ctrl['paused'],binding=binding,control_epoch=ctrl['epoch']))
                by_issue={t['issue']:t for t in choices}
                stale=[]
                for issue,(entry,_) in previous.items():
                    t=by_issue.get(issue)
                    if not t or t['paused'] or any(t[k]!=entry[k] for k in ('binding','control_epoch','repair_revision')): stale.append(issue)
                return dict(original_revision=sha(original),head=sha(head),history=entries,tasks=choices,imported_project_id=target,
                            historical_review_only=True,stale_source_issues=sorted(stale),**FLAGS)
            if mode=='download':
                blob=original if revision==sha(original) else next((r.snapshot for r,d in zip(rows,entries) if d['revision']==revision),None)
                if blob is None: raise HTTPException(404,'版本不存在')
                return Response(blob,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="udf-cumulative-review-only.zip"','Cache-Control':'no-store'})
            if len(entries)>=MAX_REVISIONS or req.parent_revision!=sha(head): raise ValueError('累计父版本已变化或达到上限')
            binding,baseline=ia.current_task(db,target,req.issue,src)
            epoch=active_epoch(db,target,req.issue)
            no_unresolved(db,target,req.issue)
            if db.scalar(select(ModelAttempt.id).where(ModelAttempt.project_id==target,ModelAttempt.state=='reserved').limit(1)) is not None: raise ValueError('其他整改模型调用未结束')
            snap=ia.current_snapshot(db,target,req.issue,binding,baseline)
            if not snap or snap.revision!=req.repair_revision: raise ValueError('非唯一当前整改候选')
            frozen=ia.load_plan(db,target,req.issue,binding,baseline)
            records=ia.load_results(db,target,req.issue,binding,baseline,frozen,src[1],epoch)
            evidence=[r for r in records if r['revision']==snap.revision and r['epoch']==epoch and passed_static(r['candidate_results'])]
            if not frozen or len(evidence)!=1: raise ValueError('需要当前候选的已登记静态通过证据')
            prior=previous.get(req.issue)
            reference=src[1]
            if prior:
                if prior[0]['binding']!=binding: raise ValueError('任务复核版本已改变，须人工处理')
                _,links,_=history_for(db,target,req.issue,binding,baseline)
                ancestors={x['parent'] for x in links}
                if prior[0]['repair_revision'] not in ancestors: raise ValueError('必须继承上次已合并整改候选')
                reference=prior[1]
            merged,hashes,changed=combine(original,head,reference,snap.snapshot)
            if sha(merged) in {sha(original),*(x['revision'] for x in entries)}: raise ValueError('禁止重复版本或回退提交')
            plans[req.issue]=frozen
            if any(not passed_static(ia.static_checks(merged,p['cases'],inventory(src[1]))) for p in plans.values()):
                raise ValueError('累计合并破坏已有静态验收条件')
            record=dict(protocol='r11d-review-merge-v1',project_id=pid,interview_id=iid,sequence=len(entries)+1,handoff=nd.digest(h),
                        issue=req.issue,binding=binding,control_epoch=epoch,repair_revision=snap.revision,reference_revision=sha(reference),
                        parent_revision=sha(head),revision=sha(merged),files=hashes,changed_paths=changed,
                        static_plan=ia.digest(frozen),static_evidence=evidence[0]['fingerprint'],**FLAGS)
            integration_report=ir.static_report(merged,plan)
            fingerprint=nd.digest(record)
            if mode=='confirm':
                if req.fingerprint!=fingerprint: raise ValueError('合并审批已失效')
                db.add(Revision(project_id=pid,interview_id=iid,sequence=record['sequence'],record=canonical(record),snapshot=merged))
                db.add(AuditLog(action=ACTION,target=f'{pid}:{iid}',detail=fingerprint));db.commit()
            return dict(record=record,fingerprint=fingerprint,saved=mode=='confirm',integration_report=integration_report,**FLAGS)
    except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile,IntegrityError,RecursionError,OSError):
        raise HTTPException(409,'累计合并校验失败：请核对当前任务、静态证据、版本链及文件范围') from None

@router.get('')
def status(pid:int,iid:int): return operate(pid,iid,'status')
@router.post('/preview')
def preview(pid:int,iid:int,req:Merge): return operate(pid,iid,'preview',req)
@router.post('/confirm')
def confirm(pid:int,iid:int,req:Confirm): return operate(pid,iid,'confirm',req)
@router.get('/{revision}')
def download(pid:int,iid:int,revision:nd.Hash): return operate(pid,iid,'download',revision=revision)

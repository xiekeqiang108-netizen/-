"""R09B read-only operator guidance. Never grants execution or approval."""
import io
import zipfile
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select, text
from ..db import SessionLocal
from ..import_tasks import sources
from .route_guards import _legacy_guard, _map_error
from .remediation_control import current_task, state, no_unresolved
from .snapshot_records import PrimarySnapshot, validate
from .iteration import resolve_parent
from .iteration_history import history_for
from .independent_acceptance import load_plan, load_results
from .business_acceptance import records
from .repair_draft import MAX_CONTEXT
from .workspace import inventory

router = APIRouter(prefix='/api/project-inspection/projects')
PATH = '/{pid}/remediation-tasks/{issue}/guided-progress'

@router.get(PATH)
def progress(pid:int, issue:str):
    try:
        _legacy_guard(); src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            binding,baseline=current_task(db,pid,issue,src)
            control=state(db,pid,issue); epoch=control['epoch']
            _,chain,_=history_for(db,pid,issue,binding,baseline)
            rows=db.scalars(select(PrimarySnapshot).where(PrimarySnapshot.project_id==pid,PrimarySnapshot.task==issue,PrimarySnapshot.binding==binding).order_by(PrimarySnapshot.revision)).all()
            for row in rows: validate(row,baseline)
            head=chain[-1]['revision'] if chain else (rows[0].revision if len(rows)==1 else None)
            plan=load_plan(db,pid,issue,binding,baseline)
            static=load_results(db,pid,issue,binding,baseline,plan,src[1],epoch)
            spec,attest=records(db,pid,issue,binding,baseline,plan,epoch,static)
            current=[r for r in static if r['revision']==head and r['epoch']==epoch and not control['paused']]
            relevant=[r for r in attest if r['revision']==head and r['epoch']==epoch and not control['paused']]
            static_pass=len(current)==1 and all(c['outcome']=='pass' for c in current[0]['candidate_results'] if c['kind']!='business_test')
            declared_pass=len(relevant)==1 and all(c['candidate']=='pass' for c in relevant[0]['outcomes'])
            blocked=False
            try: no_unresolved(db,pid,issue)
            except HTTPException as exc:
                if exc.status_code!=409: raise
                blocked=True
            if control['paused']: step='paused'
            elif blocked: step='unresolved'
            elif head is None and rows: step='ambiguous_candidate'
            elif not plan: step='freeze_plan'
            elif not head: step='create_candidate'
            elif not current: step='record_static'
            elif not static_pass: step='static_failed'
            elif not spec: step='freeze_business_spec'
            elif not relevant: step='record_external_results'
            elif not declared_pass: step='external_failed_or_unverified'
            else: step='review_only'
            return dict(project_id=pid,issue_id=issue,binding=binding,baseline=baseline,epoch=epoch,paused=control['paused'],unresolved_or_incomplete_history=blocked,head=head,candidate_count=len(rows),iteration_count=len(chain),plan_frozen=bool(plan),business_spec_frozen=bool(spec),current_static_records=len(current),static_pass=static_pass,current_external_declarations=len(relevant),external_declared_pass=declared_pass,next_step=step,review_only_preconditions=step=='review_only',guidance_only=True,execution_allowed=False,production_ready=False,delivery_allowed=False,independent_business_verified=False)
    except Exception as exc: _map_error(exc)

@router.get(PATH+'/files')
def files(pid:int,issue:str,parent_revision:str|None=Query(default=None,pattern=r'^[0-9a-f]{64}$')):
    try:
        _legacy_guard();src=sources(pid)
        with SessionLocal() as db:
            db.execute(text('BEGIN IMMEDIATE'))
            binding,baseline=current_task(db,pid,issue,src)
            control=state(db,pid,issue)
            blob=src[1] if parent_revision is None else resolve_parent(db,pid,issue,src,parent_revision)
            hashes=inventory(blob); items=[]
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for path in sorted(hashes):
                    if not path.endswith('.py'): continue
                    size=z.getinfo(path).file_size
                    reason=None
                    if len(path)>500 or size>MAX_CONTEXT: reason='size_or_path_limit'
                    else:
                        try: z.read(path).decode('utf-8')
                        except UnicodeError: reason='unsupported_encoding'
                    items.append(dict(path=path,size_bytes=size,sha256=hashes[path],selectable=reason is None and not control['paused'],reason='paused' if control['paused'] else reason))
            return dict(project_id=pid,issue_id=issue,binding=binding,baseline=baseline,parent_revision=parent_revision,epoch=control['epoch'],files=items,max_selected=5,context_limit=MAX_CONTEXT,metadata_only=True,execution_allowed=False)
    except Exception as exc: _map_error(exc)

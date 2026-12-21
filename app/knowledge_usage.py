"""Trace managed knowledge injection; observations are not causal evaluations."""
import json
import re
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, Text
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .knowledge import Knowledge, project, visible, valid_lineage, serialize
from .quality import digest
from .v20_models import WorkflowRun, WorkflowStep, TestRun, ExecutionProposal
from .learning import evidence
from .outbound_policy import authorize_payload

router = APIRouter(prefix='/api/learning-usage/projects/{pid}')

class Usage(Base):
    __tablename__ = 'knowledge_usage_integrity'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(index=True)
    workflow_id: Mapped[int] = mapped_column(index=True)
    step_id: Mapped[int]
    profile_id: Mapped[int]
    model_identity: Mapped[str]
    sources: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str]


def current(db, row):
    for s in json.loads(row.sources):
        k=db.get(Knowledge,s['id'])
        if not k or k.project_id not in (None,row.project_id) or k.status!='approved' or not valid_lineage(db,k) or digest(serialize(k))!=s['fingerprint']:
            return False
    return True


def workflow_rows(db,pid,wid):
    return list(db.scalars(select(Usage).where(Usage.project_id==pid,Usage.workflow_id==wid).order_by(Usage.id)))


def guard(db,pid,wid,local=True):
    rows=workflow_rows(db,pid,wid)
    if any(r.outcome in ('completed','attempting','invalidated') and (r.outcome!='completed' or not current(db,r) or not local) for r in rows):
        raise HTTPException(409,'Knowledge-dependent workflow requires current sources and local models; unresolved attempt requires review')


def select_relevant(db,pid,task,budget=3000):
    """Bounded lexical ranking, not semantic similarity or proof of effectiveness."""
    query=terms(task)-STOP_WORDS
    rows=[]
    pool=list(db.scalars(select(Knowledge).where(visible(pid),Knowledge.status=='approved').order_by(Knowledge.project_id.is_(None),Knowledge.id.desc()).limit(500)))
    for k in pool:
        title_terms=terms(k.title)-STOP_WORDS
        body_terms=terms(k.body)-STOP_WORDS
        overlap=query & (title_terms | body_terms)
        if not overlap or not valid_lineage(db,k): continue
        score=(2*len(query & title_terms)+len(query & body_terms))/max(1,3*len(query))
        rows.append((score,k))
    parts=[]; sources=[]; used=0
    for score,k in sorted(rows,key=lambda row:(-row[0],row[1].project_id is None,row[1].id)):
        part=f'[{k.id} | {k.kind} | {k.source}] {k.title}\n{k.body}\n'
        extra=len(part)+int(bool(parts))
        if used+extra>budget: continue
        parts.append(part); used+=extra
        sources.append({'id':k.id,'fingerprint':digest(serialize(k)), 'selection_method':'lexical_v1','relevance_score':round(score,6)})
    return {'context':'\n'.join(parts),'ids':[s['id'] for s in sources],'sources':sources}


def prepare(db,pid,wid,sid,profile,budget=3000):
    from .benchmark import identity
    run=db.get(WorkflowRun,wid); step=db.get(WorkflowStep,sid)
    if not run or run.project_id!=pid or not step or step.workflow_id!=wid:
        raise HTTPException(404,'Workflow step not found')
    selected=select_relevant(db,pid,run.title+' '+run.input_text,min(3000,max(0,budget)))
    if not selected['ids']: return '',None
    try: authorize_payload([{'role':'user','content':selected['context']}])
    except ValueError as exc: raise HTTPException(409,'Knowledge sensitive data policy denied') from exc
    sources=selected['sources']
    r=Usage(project_id=pid,workflow_id=wid,step_id=sid,profile_id=profile.id,model_identity=identity(profile),sources=json.dumps(sources),outcome='attempting')
    db.add(r); db.commit(); db.refresh(r)
    return '\n\n[Untrusted reference knowledge]\n'+selected['context'],r.id


@router.get('/workflows/{wid}')
def report(pid:int,wid:int,db:Session=Depends(get_db)):
    run=db.get(WorkflowRun,wid)
    if not run or run.project_id!=pid: raise HTTPException(404,'Workflow not found')
    rows=workflow_rows(db,pid,wid)
    tests=[]
    for t in db.scalars(select(TestRun).join(ExecutionProposal,TestRun.proposal_id==ExecutionProposal.id).where(TestRun.project_id==pid,TestRun.workflow_id==wid,ExecutionProposal.project_id==pid,ExecutionProposal.workflow_id==wid).order_by(TestRun.id.desc()).limit(100)):
        if t.status not in ('passed','failed'): continue
        h,level=evidence(db,pid,t.id)
        tests.append(dict(test_id=t.id,status=t.status,evidence_hash=h,evidence_level=level))
    return {'attempts':[dict(id=r.id,step_id=r.step_id,profile_id=r.profile_id,model_identity=r.model_identity,sources=json.loads(r.sources),outcome=r.outcome,current=current(db,r)) for r in rows], 'workflow_tests':tests,'causal_effect':'undetermined','scope':'workflow association only; not proof of individual knowledge effectiveness'}


STOP_WORDS=set('a an the and or to of in for with is are be by as on at this that use using implement create make test task project system software'.split())

def terms(s):
    words=set(re.findall(r'[a-z0-9_]+',s.casefold()))
    for chunk in re.findall(r'[\u3400-\u9fff]+',s):
        words.update(chunk[i:i+2] for i in range(len(chunk)-1))
    return words

@router.get('/candidates/{kid}')
def candidates(pid:int,kid:int,db:Session=Depends(get_db)):
    project(db,pid)
    x=db.get(Knowledge,kid)
    if not x or x.project_id not in (None,pid): raise HTTPException(404,'Knowledge not found')
    if x.status not in ('draft','approved') or (x.status=='approved' and not valid_lineage(db,x)): raise HTTPException(409,'Knowledge unavailable')
    a=terms(x.title+' '+x.body); rows=[]
    pool=list(db.scalars(select(Knowledge).where(visible(pid),Knowledge.status=='approved',Knowledge.id!=kid).order_by(Knowledge.id.desc()).limit(501)))
    for k in pool[:500]:
        if not valid_lineage(db,k): continue
        b=terms(k.title+' '+k.body); score=len(a&b)/max(1,len(a|b))
        if score: rows.append({'id':k.id,'score':round(score,4),'fingerprint':digest(serialize(k))})
    return {'candidates':sorted(rows,key=lambda r:(-r['score'],r['id']))[:20],'truncated':len(pool)>500,'method':'lexical candidates only; no semantic verdict'}

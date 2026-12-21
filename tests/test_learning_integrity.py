"""Regression cases for L03/L04; synthetic runner metadata, no external model."""
import pytest
from test_v20 import client, project_and_profile
from app.db import SessionLocal
from app.v20_models import TestRun as RunRecord, ExecutionProposal
from app.quality import QualityEvidence, digest
from app import strategy
from app.strategy_insights import GUIDANCE


def runner(pid):
    with SessionLocal() as db:
        p=ExecutionProposal(project_id=pid,title='fixture',patch_text='fixture patch')
        db.add(p); db.flush()
        t=RunRecord(project_id=pid,proposal_id=p.id,test_name='synthetic runner',status='passed',exit_code=0)
        db.add(t); db.flush()
        db.add(QualityEvidence(proposal_id=p.id,test_id=t.id,fingerprint='fixture',source_fingerprint='fixture',patch_fingerprint=digest(p.patch_text)))
        db.commit(); return t.id,p.id


def post(url,data=None,expected=200):
    r=client.post(url,json=data) if data is not None else client.post(url)
    assert r.status_code==expected,r.text
    return r.json()


def lesson(pid,global_scope=False):
    tid,proposal=runner(pid)
    base=f'/api/v35/projects/{pid}/lessons'
    x=post(base,{'test_id':tid,'title':'Integrity lesson','body':'Validate input at boundary'})
    x=post(f'{base}/{x["id"]}/approve',{'fingerprint':x['fingerprint'],'global_scope':global_scope})
    return x,tid,proposal


def revision(pid,kid,title,global_scope=False):
    base=f'/api/projects/{pid}/knowledge'
    x=post(base,{'kind':'practice','title':title,'body':'Revision body','source':'human review','previous_id':kid,'global_scope':global_scope})
    post(f'{base}/{x["id"]}/decision?approved=true')
    return x['id']


def ids(pid):
    return client.get(f'/api/projects/{pid}/knowledge/context').json()['ids']


@pytest.mark.parametrize('change',['test','patch','withdraw'])
def test_source_invalidates_revisions_and_global_context(change):
    p,_=project_and_profile(); q,_=project_and_profile(); pid=p['id']; other=q['id']
    x,tid,proposal=lesson(pid,True)
    k2=revision(pid,x['knowledge_id'],'First revision',True)
    k3=revision(pid,k2,'Second revision',True)
    assert k3 in ids(pid) and k3 in ids(other)
    if change=='withdraw':
        post(f'/api/v35/projects/{pid}/lessons/{x["id"]}/withdraw')
    else:
        with SessionLocal() as db:
            if change=='test': db.get(RunRecord,tid).output='changed evidence'
            else: db.get(ExecutionProposal,proposal).patch_text='changed patch'
            db.commit()
    assert k3 not in ids(pid) and k3 not in ids(other)
    post(f'/api/projects/{pid}/knowledge',{'kind':'practice','title':'Invalid child','body':'child','source':'review','global_scope':True,'previous_id':k3},expected=409)


@pytest.mark.parametrize('change',['lesson','feedback'])
def test_strategy_provenance_blocks_activation_and_pinned_retry(change):
    p,profile=project_and_profile(); pid=p['id']; x,_,_=lesson(pid)
    feedback=[]
    for _ in range(2):
        tid,_=runner(pid); feedback.append(tid)
        post(f'/api/v56/projects/{pid}/lessons/{x["id"]}/feedback',{'test_id':tid,'outcome':'unhelpful'})
    url=f'/api/v74/projects/{pid}/strategy-insights/analyst'
    preview=client.get(url).json(); assert preview['eligible'],preview
    s=post(url+'/draft',{'fingerprint':preview['fingerprint']})
    base=f'/api/v64/projects/{pid}/strategies'; act=base+'/roles/analyst/activate'
    post(base+f'/{s["id"]}/approve',{'approved':True,'fingerprint':s['fingerprint']})
    post(act,{'approved':True,'strategy_id':s['id']})
    run=post(f'/api/projects/{pid}/v2/workflows',{'title':'Pinned','input_text':'fixture input'})
    from app.v20_models import WorkflowStep
    from fastapi import HTTPException
    with SessionLocal() as db:
        step=db.get(WorkflowStep,run['steps'][0]['id'])
        assert GUIDANCE in strategy.guidance(db,pid,step)
    if change=='lesson': post(f'/api/v35/projects/{pid}/lessons/{x["id"]}/withdraw')
    else:
        with SessionLocal() as db:
            db.get(RunRecord,feedback[0]).output='changed feedback evidence'; db.commit()
    with SessionLocal() as db:
        step=db.get(WorkflowStep,run['steps'][0]['id'])
        with pytest.raises(HTTPException) as exc: strategy.guidance(db,pid,step)
        assert exc.value.status_code==409
    post(base+f'/{s["id"]}/approve',{'approved':True,'fingerprint':s['fingerprint']},409)
    post(act,{'approved':True,'expected_active':s['id']})
    post(act,{'approved':True,'strategy_id':s['id']},409)


def test_stale_draft_approval_and_direct_context():
    p,_=project_and_profile(); pid=p['id']; x,tid,_=lesson(pid)
    assert x['knowledge_id'] in ids(pid)
    base=f'/api/projects/{pid}/knowledge'
    r=post(base,{'kind':'practice','title':'Pending revision','body':'review','source':'review','previous_id':x['knowledge_id']})
    with SessionLocal() as db:
        db.get(RunRecord,tid).output='evidence updated'; db.commit()
    result=client.get(base+'/context').json()
    assert x['knowledge_id'] not in result['ids'] and x['knowledge_id'] in result['excluded_invalid_ids']
    post(f'{base}/{r["id"]}/decision?approved=true',expected=409)
    feedback_tid,_=runner(pid)
    post(f'/api/v56/projects/{pid}/lessons/{x["id"]}/feedback',{'test_id':feedback_tid,'outcome':'helpful'},409)
    assert client.get(f'/api/v56/projects/{pid}/lessons/{x["id"]}/feedback').json()['recommendation']=='inactive'


def test_legacy_generated_guidance_quarantined():
    p,_=project_and_profile(); pid=p['id']
    base=f'/api/v64/projects/{pid}/strategies'
    s=post(base,{'role':'analyst','body':GUIDANCE})
    post(base+f'/{s["id"]}/approve',{'approved':True,'fingerprint':s['fingerprint']},409)
    with SessionLocal() as db:
        db.get(strategy.Strategy,s['id']).approved=True; db.commit()
    post(base+'/roles/analyst/activate',{'approved':True,'strategy_id':s['id']},409)
    # Manually authored ordinary strategy remains usable.
    manual=post(base,{'role':'analyst','body':'Confirm acceptance criteria'})
    post(base+f'/{manual["id"]}/approve',{'approved':True,'fingerprint':manual['fingerprint']})
    post(base+'/roles/analyst/activate',{'approved':True,'strategy_id':manual['id']})

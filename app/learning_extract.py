"""Deterministic, local extraction of evidence observations, not causal claims."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from .db import get_db
from .learning import Draft, create, evidence
from .v20_models import TestRun

router = APIRouter(prefix='/api/v46/projects/{pid}/learning')

@router.post('/tests/{tid}/extract')
def extract(pid:int, tid:int, db:Session=Depends(get_db)):
    _, level = evidence(db,pid,tid)
    t=db.get(TestRun,tid)
    if t.status=='passed' and t.exit_code==0:
        observation='Recorded test passed. This does not establish coverage or causality.'
        action='Review acceptance coverage and reproduce before reusing the solution.'
    elif t.status=='failed':
        observation='Recorded test failed. Root cause is not established.'
        action='Distinguish environment failure from code failure; reproduce before proposing a fix.'
    else:
        raise HTTPException(409,'Inconsistent test outcome')
    # Never copy raw logs, prompts, commands, credentials or model output.
    return create(pid,Draft(test_id=tid,title=f'Test {tid}: {t.status}',body=f'{observation}\nEvidence level: {level}.\nRecommended review: {action}'),db)

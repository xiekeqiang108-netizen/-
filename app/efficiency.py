"""Read-only workflow diagnostics and per-attempt model-call timing."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, Session
from .db import Base, get_db
from .v20_models import WorkflowRun, WorkflowStep
from .collaboration import Handoff

router = APIRouter(prefix='/api/v95')

class StepMetric(Base):
    __tablename__ = 'step_metrics_v95'
    id: Mapped[int] = mapped_column(primary_key=True)
    step_id: Mapped[int] = mapped_column(ForeignKey('workflow_steps.id'), index=True)
    profile_id: Mapped[int]
    elapsed_ms: Mapped[int]
    input_chars: Mapped[int]
    output_chars: Mapped[int]
    outcome: Mapped[str]

@router.get('/projects/{pid}/workflows/{wid}/efficiency')
def efficiency(pid: int, wid: int, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, wid)
    if not run or run.project_id != pid:
        raise HTTPException(404, 'Workflow not found')
    rows = db.scalars(select(WorkflowStep).where(WorkflowStep.workflow_id == wid).order_by(WorkflowStep.id)).all()
    result = []
    for step in rows:
        metrics = db.scalars(select(StepMetric).where(StepMetric.step_id == step.id)).all()
        h = db.get(Handoff, step.id)
        result.append(dict(step_id=step.id, role=step.role_code, status=step.status,
                           approval=h.state if h else None, attempts=len(metrics),
                           failed_attempts=sum(m.outcome == 'failed' for m in metrics),
                           elapsed_ms=sum(m.elapsed_ms for m in metrics),
                           input_chars=sum(m.input_chars for m in metrics),
                           output_chars=sum(m.output_chars for m in metrics)))
    return dict(workflow_id=wid, steps=result,
                measured_attempts=sum(r['attempts'] for r in result),
                measured_ms=sum(r['elapsed_ms'] for r in result),
                measurement_scope='model call and structured output validation; excludes approval wait; legacy attempts unmeasured',
                tokens_estimated=False)

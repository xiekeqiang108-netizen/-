"""Project-scoped routing preview. Never sends prompts or reserves real budget."""
from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import StrictBool
from .code_context import SourceGrant
from .import_issues import blocked
from sqlalchemy.orm import Session
from .db import get_db
from .models import Project, AIProfile
from .routing import RouteRequest, recommend
from .model_gateway import policy, call_balances, validate_profile
from .project_policy import authorize_project
from .secret_policy import authorize_cloud, credential
from .budget import check_budget

router = APIRouter(prefix='/api/v73')

class Preview(RouteRequest):
    allow_cloud: StrictBool = False

@router.post('/projects/{pid}/preview')
def preview(pid: int, req: Preview, db: Session = Depends(get_db)):
    if not db.get(Project, pid):
        raise HTTPException(404, 'Unknown project')
    try:
        cfg = policy()
        candidates = recommend(req, db)['candidates']
    except (ValueError, TypeError, ArithmeticError):
        raise HTTPException(503, 'Invalid model policy') from None
    accepted, denied = [], []
    day = datetime.now(timezone.utc).date().isoformat()
    for candidate in candidates:
        p = db.get(AIProfile, candidate['profile_id'])
        local = candidate['local']
        try:
            authorize_project(p, pid, local)
            if blocked(db, pid) or validate_profile(p) != local:
                raise ValueError('Project policy')
            key = credential(p)
            if req.input_tokens * 4 > cfg['max_input_chars']:
                raise ValueError('Preview input limit')
            if not local:
                authorize_cloud(p)
                if db.get(SourceGrant, pid) or (p.api_key_env and not key):
                    raise ValueError('Source restriction or missing credential')
                if any(not row['remaining'] for row in call_balances(db, day, cfg).values()):
                    raise ValueError('Call limit')
                candidate = {**candidate, 'credential_required': not bool(key)}
                # Approximation only; actual gateway enforces actual character and budget limits.
                cost = check_budget(db, p, pid, day, [{'role':'user','content':'x' * (req.input_tokens * 4)}], req.output_tokens)
                estimated = Decimal(cost) / 1000000
                if estimated > req.max_estimated_usd:
                    raise ValueError('Preview cost limit')
                candidate = {**candidate, 'budget_estimated_usd': str(estimated)}
            accepted.append(candidate)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            denied.append({'profile_id': p.id, 'reason': 'policy_or_budget_denied'})
    return {'recommended': accepted[0] if accepted else None, 'candidates': accepted, 'denied': denied, 'advisory_only': True, 'automatic_fallback': False}

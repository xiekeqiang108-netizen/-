"""Standalone acceptance gate candidate; no source execution or UDF integration."""
from dataclasses import dataclass
from enum import Enum
import re

class Outcome(str, Enum):
    PASS = 'pass'
    FAIL = 'fail'
    NOT_RUN = 'not_run'

@dataclass(frozen=True)
class Evidence:
    project: str
    task: str
    revision: str
    case: str
    outcome: Outcome
    artifact_sha256: str

@dataclass(frozen=True)
class Gate:
    project: str
    task: str
    revision: str
    required_cases: tuple[str, ...]
    dependencies: tuple[str, ...] = ()

@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: tuple[str, ...]


def evaluate(gate: Gate, evidence: list[Evidence], *, approved_revision: str | None,
             human_accepted_revision: str | None, closed_dependencies: set[str],
             issue_reappeared: bool = False) -> Decision:
    """Pure policy evaluator. Inputs must come from trusted, authenticated records.

    Hash shape is checked here; artifact existence, content integrity, actor identity,
    approval revocation and transactional persistence belong to the integration layer.
    """
    reasons = []
    if not gate.project or not gate.task or not re.fullmatch(r'[0-9a-f]{64}', gate.revision):
        reasons.append('invalid_identity_or_revision')
    if approved_revision != gate.revision:
        reasons.append('approval_missing_or_stale')
    if human_accepted_revision != gate.revision:
        reasons.append('human_acceptance_missing_or_stale')
    if issue_reappeared:
        reasons.append('issue_reappeared')
    if gate.task in gate.dependencies or not set(gate.dependencies) <= closed_dependencies:
        reasons.append('dependencies_unresolved')
    if not gate.required_cases or len(set(gate.required_cases)) != len(gate.required_cases) or any(not x.strip() for x in gate.required_cases):
        reasons.append('invalid_required_cases')
    for case in gate.required_cases:
        matches = [e for e in evidence if (e.project,e.task,e.revision,e.case) == (gate.project,gate.task,gate.revision,case)]
        if len(matches) != 1:
            reasons.append(f'{case}:missing_or_ambiguous_evidence')
        elif matches[0].outcome != Outcome.PASS:
            reasons.append(f'{case}:not_passed')
        elif not re.fullmatch(r'[0-9a-f]{64}',matches[0].artifact_sha256):
            reasons.append(f'{case}:invalid_artifact_hash')
    return Decision(not reasons, tuple(reasons))

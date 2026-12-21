"""Release candidate status: diagnostics never imply production approval."""
from .version import RELEASE
from fastapi import APIRouter
from .diagnostics import diagnostics
from .interruption import report
from .db import get_db
from fastapi import Depends
from sqlalchemy.orm import Session

router = APIRouter(prefix='/api/v60')

@router.get('/readiness')
def readiness(db: Session = Depends(get_db)):
    checks = diagnostics()
    interrupted = {k: len(v) for k, v in report(db).items()}
    blockers = ['windows_acceptance', 'real_model_workflow', 'docker_execution',
                'production_recovery', 'long_running_resource_test', 'security_review',
                'browser_acceptance', 'historical_database_upgrade', 'multi_user_isolation',
                'full_suite_exit_stability']
    if checks['database']['status'] != 'ok':
        blockers.append('database_integrity')
    if any(interrupted.values()):
        blockers.append('interrupted_work')
    if not checks['docker_on_path']:
        blockers.append('docker_missing')
    if checks['free_disk_bytes'] < 1024 ** 3:
        blockers.append('low_disk_space')
    if not checks['git_on_path']:
        blockers.append('git_missing')
    return {'release': RELEASE, 'production_ready': False,
            'diagnostics': checks, 'interrupted_counts': interrupted, 'blockers': blockers}

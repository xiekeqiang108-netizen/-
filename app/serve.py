"""Supported single-process server entrypoint; locks and snapshots before app import."""
import os
import sys
from .runtime_lock import exclusive, RuntimeBusy
from .startup_preflight import runtime_root, safe_path, backup_before_start, port_available
from .security import owner_token_configured


def main():
    if not owner_token_configured():
        print('Startup blocked: configure owner password (32+ characters).', file=sys.stderr)
        return 2
    try:
        root = safe_path(runtime_root())
        if not root.is_dir():
            raise ValueError('Runtime directory must already exist')
        with exclusive(root):
            if not port_available():
                print('Startup blocked: port 8000 is busy.', file=sys.stderr)
                return 2
            from .project_recovery import guard
            try:
                guard(root)
            except RuntimeError:
                print('Startup blocked. Run python -m app.project_recovery offline.', flush=True)
                return 2
            if safe_path(root / '.udf-delivery' / 'pending.json').exists():
                print('Startup blocked. Run python -m app.delivery_recovery --pending offline.', flush=True)
                return 2
            backup = backup_before_start(root)
            if backup:
                print('Verified pre-start database snapshot: '+backup.name, flush=True)
            import uvicorn
            from .main import app
            uvicorn.run(app, host='127.0.0.1', port=8000, workers=1, proxy_headers=False)
    except (RuntimeBusy, OSError, ValueError, RuntimeError) as exc:
        print('Startup blocked: '+type(exc).__name__+'. See environment report and offline recovery guide.', file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    sys.exit(main())

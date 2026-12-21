"""Local targeted stop. Never releases unknown execution state."""
import argparse
import json
import sys
from fastapi import HTTPException
from ..db import DB_PATH
from .cumulative_test import stop


def main():
    p=argparse.ArgumentParser(description='Local R11E targeted stop; not recovery')
    p.add_argument('--project',type=int,required=True);p.add_argument('--interview',type=int,required=True)
    p.add_argument('--grant',required=True);p.add_argument('--approval');p.add_argument('--confirm-local-admin',action='store_true',required=True)
    a=p.parse_args()
    if not DB_PATH.is_file(): p.error('Original database missing')
    try:
        print(json.dumps(stop(a.project,a.interview,a.grant,a.approval),ensure_ascii=False,indent=2));return 0
    except (ValueError,HTTPException) as exc:
        print(str(exc),file=sys.stderr);return 2
    except Exception:
        print('Stop state unknown; keep blocked',file=sys.stderr);return 3

if __name__=='__main__': sys.exit(main())

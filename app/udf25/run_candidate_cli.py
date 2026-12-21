"""Local operator only. Stop the Web server and other writers before running."""
import argparse
import json
import sys
from fastapi import HTTPException
from ..db import DB_PATH
from .isolated_runner import run
from ..runtime_lock import exclusive, RuntimeBusy


def main():
    p=argparse.ArgumentParser(description='R07 one-shot local Docker candidate test; not acceptance')
    p.add_argument('--project',type=int,required=True)
    p.add_argument('--issue',required=True)
    p.add_argument('--intent',required=True)
    p.add_argument('--claim-fingerprint',required=True)
    p.add_argument('--confirm-local-offline',action='store_true',required=True)
    args=p.parse_args()
    if not DB_PATH.is_file(): p.error('Database missing; initialize R07 Web system first, then stop it')
    try:
        with exclusive():
            result=run(args.project,args.issue,args.intent,args.claim_fingerprint)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result['state']=='exit_zero_unverified' else 1
    except (HTTPException,ValueError,RuntimeBusy) as exc:
        print(str(exc),file=sys.stderr); return 2
    except Exception:
        print('Execution state unknown or database error; inspect records and Docker before any retry',file=sys.stderr); return 3

if __name__=='__main__': sys.exit(main())

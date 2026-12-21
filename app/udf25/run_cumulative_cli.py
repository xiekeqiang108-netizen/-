"""Local operator only: stop Web and other managed writers before running."""
import argparse
import json
import sys
from fastapi import HTTPException
from ..db import DB_PATH
from ..runtime_lock import exclusive, RuntimeBusy
from .cumulative_test import run

def main():
    p=argparse.ArgumentParser(description='Local cumulative candidate test or frozen CLI example, NOT production acceptance')
    p.add_argument('--project',type=int,required=True);p.add_argument('--interview',type=int,required=True)
    p.add_argument('--grant',required=True);p.add_argument('--fingerprint',required=True)
    p.add_argument('--confirm-local-offline',action='store_true',required=True);a=p.parse_args()
    if not DB_PATH.is_file(): p.error('Original database missing; initialize using Web first, then stop it')
    try:
        with exclusive(): result=run(a.project,a.interview,a.grant,a.fingerprint)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if (result['oracle_result']['outcome']=='pass' if 'oracle_result' in result else result['state']=='exit_zero_unverified') else 1
    except (HTTPException,ValueError,RuntimeBusy) as exc:
        print(str(exc),file=sys.stderr);return 2
    except Exception:
        print('Execution unknown; keep blocked and inspect locally',file=sys.stderr);return 3

if __name__=='__main__': sys.exit(main())

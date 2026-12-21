"""Offline only: stop UDF and all database writers before running restore."""
import argparse
from .services import restore_backup, create_backup
from .diagnostics import diagnostics
import json

def _main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['diagnose','backup','restore'])
    parser.add_argument('filename', nargs='?')
    parser.add_argument('--confirm-offline', action='store_true')
    args=parser.parse_args()
    if args.action=='diagnose': print(json.dumps(diagnostics(), indent=2))
    elif args.action=='backup': print(create_backup())
    else:
        if not args.confirm_offline or not args.filename: parser.error('Stop all writers; supply filename and --confirm-offline')
        print('Safety backup:', restore_backup(args.filename))
        print('Restored member accounts are disabled; create new members and grant access again. Review restored approval and scheduler state before use.')

def main():
    from .runtime_lock import exclusive
    with exclusive():
        return _main()

if __name__=='__main__': main()

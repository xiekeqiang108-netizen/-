"""Trusted service adapter. External manifest publication is caller's responsibility.
Never expose raw Store or connection to untrusted callers.
"""
import sqlite3, time, hmac
from .storage import StorageGuard, checkpoint_connection, verify_checkpoint

class SecuredCommands:
    def __init__(self, store, key):
        if not isinstance(store, StorageGuard): raise TypeError('StorageGuard required')
        if not isinstance(key, bytes) or len(key)<32: raise ValueError('invalid key')
        self.store=store; self.key=key
    def execute(self, manifest, project, request_id, expected_head, action, **args):
        # Verify and sign under the same write transaction; no TOCTOU window.
        with self.store.tx() as c:
            actual=checkpoint_connection(c,self.key)
            if actual != manifest: raise ValueError('trusted checkpoint mismatch')
            result=self.store.execute(project,request_id,expected_head,action,**args)
            successor=checkpoint_connection(c,self.key)
        return result,successor

def retry_locked(operation, *, attempts=3, delay=.05):
    if not 1<=attempts<=5 or not 0<=delay<=1: raise ValueError('invalid retry policy')
    for i in range(attempts):
        try: return operation()
        except sqlite3.OperationalError as e:
            if getattr(e,'sqlite_errorcode',0)&255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) or i==attempts-1: raise
            time.sleep(delay*(i+1))

def verified_backup(store, destination, key, manifest):
    # Copy is verified against externally supplied checkpoint, not self-certified.
    store.backup(destination)
    try: verify_checkpoint(destination,key,manifest)
    except BaseException:
        # Keep suspect copy for investigation; never report it as valid.
        raise
    return destination

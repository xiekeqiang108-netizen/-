import hashlib
import json


def fingerprint(pid, role, body):
    return hashlib.sha256(
        json.dumps([pid, role, body], ensure_ascii=False).encode()
    ).hexdigest()

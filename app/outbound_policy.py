"""Conservative outbound text guard. Not a complete DLP system."""
import os
import re
import unicodedata

CREDENTIAL_PATTERNS = (
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----', re.I),
    re.compile(r'\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{30,})\b'),
    re.compile(r'\b(?:password|passwd|api[_ -]?key|access[_ -]?token|client[_ -]?secret)\s*[\"\']?\s*[:=]\s*[\"\']?[^\s\"\',;]{8,}', re.I),
)
EMAIL = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
PATTERNS = CREDENTIAL_PATTERNS + (EMAIL,)


def authorize_payload(messages):
    """Reject rather than silently redact; never include matched text in errors."""
    parts = []
    for message in messages:
        if not isinstance(message, dict) or set(message) != {'role', 'content'} or message['role'] not in ('system','user','assistant') or not isinstance(message['content'], str):
            raise ValueError('Unsupported outbound message format')
        parts.append(unicodedata.normalize('NFKC', message['content']))
    payload = '\n'.join(parts)
    reject_credentials(payload)
    if EMAIL.search(payload):
        raise ValueError('Outbound sensitive data policy denied')


def reject_credentials(text):
    """Check credentials without applying the cloud-only email restriction."""
    payload = unicodedata.normalize('NFKC', text)
    protected = {os.getenv('UDF_OWNER_TOKEN', '')}
    # Only explicitly registered credential references, not arbitrary environment values.
    import json
    bindings = json.loads(os.getenv('UDF_CREDENTIAL_BINDINGS', '{}'))
    if not isinstance(bindings, dict):
        raise ValueError('Invalid credential bindings')
    protected.update(os.getenv(name, '') for name in bindings)
    if any(len(value) >= 8 and unicodedata.normalize('NFKC', value) in payload for value in protected) or any(pattern.search(payload) for pattern in CREDENTIAL_PATTERNS):
        raise ValueError('Outbound sensitive data policy denied')

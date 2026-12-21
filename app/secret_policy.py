"""Explicit credential-to-endpoint binding, controlled by the process operator."""
import json
import os
import re
from urllib.parse import urlsplit


def credential(profile):
    name = profile.api_key_env
    if not name:
        return ''
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) or name.upper().startswith('UDF_OWNER'):
        raise ValueError('Credential reference denied')
    key = os.getenv(name, '')
    if not key:
        return ''
    try:
        bindings = json.loads(os.getenv('UDF_CREDENTIAL_BINDINGS', '{}'))
        allowed = bindings.get(name) if isinstance(bindings, dict) else None
    except ValueError:
        raise ValueError('Invalid credential binding configuration') from None
    if not isinstance(allowed, str) or allowed.rstrip('/') != profile.base_url.rstrip('/'):
        raise ValueError('Credential endpoint not authorized')
    return key


def authorize_cloud(profile):
    try:
        endpoints = json.loads(os.getenv('UDF_CLOUD_ENDPOINTS', '[]'))
    except ValueError:
        raise ValueError('Invalid cloud endpoint configuration') from None
    if not isinstance(endpoints, list) or profile.base_url.rstrip('/') not in endpoints:
        raise ValueError('Cloud endpoint not authorized')

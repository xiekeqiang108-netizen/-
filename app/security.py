"""Strict local HTTP single-owner boundary; not a multi-tenant system."""
import base64
import binascii
import os
import re
import secrets
from starlette.responses import JSONResponse

LOCAL_HOSTS = {b'127.0.0.1:8000', b'localhost:8000'}
MEMBER_READ = re.compile(r'/api/v85/member/projects(?:/[0-9]+/tasks)?')
SINGLE_HEADERS = {b'host', b'authorization', b'origin', b'sec-fetch-site'}
WEAK_OWNER_PASSWORD_ENV = 'UDF_ALLOW_WEAK_OWNER_PASSWORD'


def minimum_owner_token_length():
    # 仅本机显式测试开关允许短密码；默认仍强制 32 位。
    return 1 if os.getenv(WEAK_OWNER_PASSWORD_ENV) == '1' else 32


def owner_token_configured():
    return len(os.getenv('UDF_OWNER_TOKEN', '')) >= minimum_owner_token_length()


class OwnerBoundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'websocket':
            await send({'type': 'websocket.close', 'code': 1008})
            return
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)

        async def no_store(message):
            if message['type'] == 'http.response.start':
                headers = [(k, v) for k, v in message.get('headers', []) if k.lower() != b'cache-control']
                message = dict(message, headers=headers + [(b'cache-control', b'no-store')])
            await send(message)

        async def reject(status, detail, challenge=False):
            response = JSONResponse({'detail': detail}, status_code=status,
                headers={'WWW-Authenticate': 'Basic realm="UDF"'} if challenge else {})
            await response(scope, receive, no_store)

        headers = {}
        for key, value in scope['headers']:
            key = key.lower()
            if (key in SINGLE_HEADERS and key in headers) or key == b'forwarded' or key.startswith(b'x-forwarded-'):
                return await reject(403, 'Ambiguous or proxy request denied')
            headers[key] = value
        peer = scope.get('client')
        if (not peer or peer[0] != '127.0.0.1' or scope['scheme'] != 'http'
                or headers.get(b'host', b'').lower() not in LOCAL_HOSTS):
            return await reject(403, 'Local HTTP access only (127.0.0.1:8000)')
        origin = headers.get(b'origin')
        if (headers.get(b'sec-fetch-site', b'').lower() in (b'cross-site', b'same-site')
                or (origin is not None and origin.lower() != b'http://' + headers[b'host'].lower())):
            return await reject(403, 'Cross-origin request denied')
        token = os.getenv('UDF_OWNER_TOKEN', '')
        if not owner_token_configured():
            return await reject(503, 'Configure UDF_OWNER_TOKEN (at least 32 characters)')
        # Exact read-only exceptions; the member routes authenticate independently.
        if scope['method'] == 'GET' and MEMBER_READ.fullmatch(scope['path']):
            return await self.app(scope, receive, no_store)
        try:
            scheme, encoded = headers.get(b'authorization', b'').split(b' ', 1)
            supplied = base64.b64decode(encoded, validate=True)
            valid = scheme.lower() == b'basic' and secrets.compare_digest(supplied, b'owner:' + token.encode())
        except (ValueError, binascii.Error):
            valid = False
        if not valid:
            return await reject(401, 'Owner authentication required', True)
        await self.app(scope, receive, no_store)

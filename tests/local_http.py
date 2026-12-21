"""In-process TestClient configured like the supported IPv4 local HTTP listener.
Older Starlette versions lack the client keyword, so inject only the test transport
peer via an ASGI adapter. Explicit non-local test peers are not rewritten.
"""
from fastapi.testclient import TestClient as StarletteClient


def TestClient(app, *args, base_url='http://127.0.0.1:8000', client=('127.0.0.1', 50000), **kwargs):
    async def transport_scope(scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            scope = dict(scope, client=client)
        await app(scope, receive, send)
    return StarletteClient(transport_scope, *args, base_url=base_url, **kwargs)

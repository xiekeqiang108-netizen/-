import asyncio
from types import SimpleNamespace
import pytest
from app.secret_policy import credential, authorize_cloud
from app import model_gateway as g


def profile(name='TEST_KEY', url='https://example.com/v1'):
    return SimpleNamespace(id=1, api_key_env=name, base_url=url, model='test')


def test_credential_binding(monkeypatch):
    monkeypatch.setenv('TEST_KEY','secret-value')
    monkeypatch.delenv('UDF_CREDENTIAL_BINDINGS',raising=False)
    with pytest.raises(ValueError): credential(profile())
    monkeypatch.setenv('UDF_CREDENTIAL_BINDINGS','{"TEST_KEY":"https://example.com/v1"}')
    assert credential(profile()) == 'secret-value'
    with pytest.raises(ValueError): credential(profile(url='https://other.example/v1'))
    with pytest.raises(ValueError): credential(profile('UDF_OWNER_TOKEN'))


def test_cloud_allowlist(monkeypatch):
    monkeypatch.delenv('UDF_CLOUD_ENDPOINTS',raising=False)
    with pytest.raises(ValueError): authorize_cloud(profile())
    monkeypatch.setenv('UDF_CLOUD_ENDPOINTS','["https://example.com/v1"]')
    authorize_cloud(profile())
    with pytest.raises(ValueError): authorize_cloud(profile(url='https://other.example/v1'))


def test_gateway_blocks_secret_before_network(monkeypatch):
    monkeypatch.setenv('TEST_KEY','secret-value')
    monkeypatch.delenv('UDF_CREDENTIAL_BINDINGS',raising=False)
    def forbidden(**kw): pytest.fail('Network client must not be created')
    monkeypatch.setattr(g.httpx,'AsyncClient',forbidden)
    with pytest.raises(RuntimeError,match='credential policy'):
        asyncio.run(g.complete(profile(url='http://127.0.0.1:11434/v1'),[]))

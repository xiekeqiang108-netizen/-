import asyncio
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select
from app import model_gateway as gateway
from app.db import SessionLocal
from app.budget import BudgetReservation
from test_udf25_r10b import setup, client, BASE


@pytest.fixture
def cloud(setup, monkeypatch):
    pid, aid, _ = setup
    p = SimpleNamespace(id=aid, model='test-model', base_url='https://example.invalid/v1',
                        api_key_env='R10B_TEST_KEY')
    calls = []

    class Fake:
        def __init__(self, **kwargs):
            calls.append(1)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            raise TimeoutError()

    monkeypatch.setattr(gateway.httpx, 'AsyncClient', Fake)
    return pid, p, calls


def totals():
    with SessionLocal() as db:
        return (db.scalar(select(func.count(gateway.ModelUsage.id)).where(gateway.ModelUsage.cloud == 1)),
                db.scalar(select(func.count(BudgetReservation.id))))


@pytest.mark.parametrize('condition', ['credential', 'grant', 'endpoint', 'daily', 'monthly',
                                       'project', 'price', 'zero', 'missing', 'sensitive'])
def test_denied_before_reservation(cloud, monkeypatch, condition):
    pid, p, calls = cloud
    cfg = json.loads(os.environ['UDF_USD_BUDGET'])
    price = cfg['prices'][str(p.id)]
    if condition == 'credential':
        monkeypatch.delenv(p.api_key_env)
    if condition == 'grant':
        monkeypatch.setenv('UDF_PROJECT_MODEL_GRANTS', '{}')
    if condition == 'endpoint':
        monkeypatch.setenv('UDF_CLOUD_ENDPOINTS', '[]')
    if condition in ('daily', 'monthly'):
        cfg[condition] = 0
    if condition == 'project':
        cfg['projects'][str(pid)] = 0
    if condition == 'price':
        price['model'] = 'different'
    if condition == 'zero':
        price['input'] = 0
    if condition == 'missing':
        del cfg['prices']
    monkeypatch.setenv('UDF_USD_BUDGET', json.dumps(cfg))
    before = totals()
    content = 'buyer@example.com' if condition == 'sensitive' else 'hello'
    with pytest.raises(RuntimeError):
        asyncio.run(gateway.complete(p, [dict(role='user', content=content)], project_id=pid))
    assert not calls and totals() == before


def test_concurrent_database_admission(cloud, monkeypatch):
    pid, p, calls = cloud
    old = totals()
    cfg = json.loads(os.environ['UDF_USD_BUDGET'])
    cfg['projects'][str(pid)] = '0.000278'
    monkeypatch.setenv('UDF_USD_BUDGET', json.dumps(cfg))
    barrier = threading.Barrier(2)

    def attempt(_):
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            try:
                gateway.admit_cloud(db, p, pid, [], 10)
                return True
            except RuntimeError:
                return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    assert totals() == tuple(x+1 for x in old)
    assert not calls


def test_atomic_rollback(cloud):
    pid, p, calls = cloud
    old = totals()
    with SessionLocal() as db:
        def fail(*args):
            raise RuntimeError('simulated failure')
        event.listen(db, 'before_commit', fail)
        with pytest.raises(RuntimeError, match='simulated'):
            gateway.admit_cloud(db, p, pid, [], 10)
    assert totals() == old


def test_timeout_keeps_budget_and_redacted_dashboard(cloud):
    pid, p, calls = cloud
    old = totals()
    with pytest.raises(RuntimeError):
        asyncio.run(gateway.complete(p, [], max_tokens=10, project_id=pid))
    assert calls == [1] and totals() == tuple(x+1 for x in old)
    result = client.get(BASE + '?project_id=' + str(pid))
    assert os.environ[p.api_key_env] not in result.text
    q = result.json()['quota']
    assert q['micros']['project'] == dict(limit=100000000, remaining=99999722, reserved=278)
    assert q['calls']['daily']['used'] >= 1
    assert totals() == tuple(x+1 for x in old)

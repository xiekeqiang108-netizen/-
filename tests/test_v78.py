import asyncio
from app import resources, scheduler, autoflow, orchestration, repair_flow


def test_resource_thresholds_and_probe_failure(monkeypatch):
    gib = 1024**3
    metrics = {'cpu_percent': 75, 'memory_available_bytes': 5*gib, 'disk_free_bytes': 10*gib}
    assert resources.assess(metrics, 'office') == ['cpu_busy', 'memory_low']
    assert resources.assess(metrics, 'development') == []
    monkeypatch.setenv('UDF_RESOURCE_MODE', 'unknown')
    monkeypatch.setattr(resources, 'sample', lambda: metrics)
    assert not resources.admission()['allowed']
    monkeypatch.setattr(resources, 'sample', lambda: (_ for _ in ()).throw(OSError()))
    assert resources.admission()['reasons'] == ['resource_probe_failed']


def test_scheduler_pauses_and_resumes_between_jobs(monkeypatch):
    called = []
    async def auto(): called.append('auto')
    def pipeline(): called.append('pipeline')
    async def repair(): called.append('repair')
    async def old(): called.append('old')
    for module, fn in [(autoflow, auto), (orchestration, pipeline), (repair_flow, repair), (scheduler, old)]:
        monkeypatch.setattr(module, 'tick', fn)
    states = iter([True, False, True, True, True, True])
    monkeypatch.setattr(resources, 'admission', lambda: {'allowed': next(states)})
    assert asyncio.run(scheduler.cycle()) is False
    assert called == ['auto']
    assert asyncio.run(scheduler.cycle()) is True
    assert called == ['auto', 'auto', 'pipeline', 'repair', 'old']

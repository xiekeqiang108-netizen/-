import sys
import os
import tempfile
import atexit
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Set before any app imports during collection. Each pytest invocation is isolated.
_runtime = tempfile.TemporaryDirectory(prefix="udf-test-")
os.environ["UDF_RUNTIME_ROOT"] = _runtime.name
os.environ["UDF_ENABLE_SCHEDULER"] = "0"
@atexit.register
def cleanup():
    from app.db import engine
    engine.dispose()
    _runtime.cleanup()

os.environ["UDF_OWNER_TOKEN"] = "test-only-token-012345678901234567890"

# D04: independent synthetic local-model quota windows for integration tests.
# Keep all attempt/audit records in the invocation DB. Never change production
# MAX_DAILY, delete evidence, or bypass the quota check. A case can still override
# the clock explicitly to test expiration, and all its model calls share one day.
import itertools
import time
import pytest

_model_test_epoch = int(time.time())
_model_test_windows = itertools.count()

@pytest.fixture(autouse=True)
def isolated_local_model_clock(request, monkeypatch):
    if not request.node.path.name.startswith('test_udf25_r'):
        return
    from app.udf25 import local_repair_model as lm
    start = _model_test_epoch + 172800 * next(_model_test_windows)
    monotonic_start = time.monotonic()
    monkeypatch.setattr(lm, 'now', lambda: start + int(time.monotonic() - monotonic_start))

"""Read-only resource admission for background work; never kills active tasks."""
import math
import os
import shutil
import time
import logging
import subprocess
import threading
from collections import deque
from fastapi import APIRouter
from .db import ROOT

router = APIRouter(prefix='/api/v78')
_history = deque(maxlen=240)
_lock = threading.Lock()


def sample():
    import psutil
    mem = psutil.virtual_memory()
    return {'cpu_percent': psutil.cpu_percent(interval=0.2),
            'memory_available_bytes': mem.available,
            'disk_free_bytes': shutil.disk_usage(ROOT).free}


def assess(metrics, mode):
    limits = {'office': (70, 6), 'development': (90, 3)}
    if mode not in limits:
        return ['invalid_resource_mode']
    for key in ('cpu_percent', 'memory_available_bytes', 'disk_free_bytes'):
        value = metrics.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return ['resource_probe_failed']
    if metrics['cpu_percent'] > 100:
        return ['resource_probe_failed']
    cpu, ram = limits[mode]
    return [reason for condition, reason in (
        (metrics['cpu_percent'] >= cpu, 'cpu_busy'),
        (metrics['memory_available_bytes'] < ram * 1024**3, 'memory_low'),
        (metrics['disk_free_bytes'] < 5 * 1024**3, 'disk_low')) if condition]


def admission():
    mode = os.getenv('UDF_RESOURCE_MODE', 'office')
    try:
        metrics = sample()
        reasons = assess(metrics, mode)
    except Exception:
        metrics, reasons = {}, ['resource_probe_failed']
    result = {'timestamp': time.time(), 'mode': mode, 'metrics': metrics,
              'allowed': not reasons, 'reasons': reasons}
    with _lock:
        if not _history or _history[-1]['reasons'] != reasons:
            logging.info('Resource admission: %s', reasons or ['allowed'])
        _history.append(result)
    return result


def gpu_status():
    # Optional telemetry only; GPU availability is not an admission guarantee.
    try:
        exe = shutil.which('nvidia-smi')
        if not exe:
            return {'status': 'unavailable', 'devices': []}
        out = subprocess.run([exe, '--query-gpu=utilization.gpu,memory.used,memory.total',
                              '--format=csv,noheader,nounits'], capture_output=True,
                             text=True, timeout=3, check=True)
        devices = []
        for line in out.stdout.splitlines():
            util, used, total = map(int, line.split(','))
            if not (0 <= util <= 100 and 0 <= used <= total and total > 0):
                raise ValueError('Invalid GPU metrics')
            devices.append({'utilization_percent': util, 'memory_used_mib': used,
                            'memory_total_mib': total})
        return {'status': 'ok' if devices else 'unavailable', 'devices': devices}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'status': 'unavailable', 'devices': []}


@router.get('/resources')
def resources():
    # Read-only diagnostics must not change scheduler admission history.
    mode = os.getenv('UDF_RESOURCE_MODE', 'office')
    try:
        metrics = sample()
        reasons = assess(metrics, mode)
    except Exception:
        metrics, reasons = {}, ['resource_probe_failed']
    with _lock:
        history = list(_history)
    return {'mode': mode, 'metrics': metrics, 'allowed': not reasons,
            'reasons': reasons, 'gpu': gpu_status(), 'recent_admissions': history}

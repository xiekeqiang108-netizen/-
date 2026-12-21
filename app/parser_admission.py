"""Process-local admission for trusted parser jobs; no automatic retry."""
import threading
from contextlib import contextmanager

_lock = threading.Lock()
_active = 0

@contextmanager
def parser_slot():
    from .resources import admission
    global _active
    decision = admission()
    mode = decision.get('mode')
    limits = {'office': 1, 'development': 2}
    if decision.get('allowed') is not True or mode not in limits:
        raise RuntimeError('系统资源不足或检测失败，暂缓解析')
    with _lock:
        if _active >= limits[mode]:
            raise RuntimeError('解析任务繁忙，请稍后重试')
        _active += 1
    try:
        yield mode
    finally:
        with _lock:
            _active -= 1


def locate_scheduled(root, relative, line, column, *, trusted=False, timeout=10):
    if trusted is not True:
        raise PermissionError('仅允许明确授权的可信本地项目')
    from .parser_gateway import locate_trusted
    with parser_slot() as mode:
        if mode == 'office' and timeout > 10:
            raise ValueError('办公模式超时上限为10秒')
        return locate_trusted(root, relative, line, column, trusted=True, timeout=timeout)

"""Bounded, session-local cache of successful Python import parsing only."""
from collections import OrderedDict
from hashlib import sha256


class ImportCache:
    def __init__(self, max_entries=2048, max_bytes=8 * 1024 * 1024):
        if not 1 <= max_entries <= 6000 or not 1 <= max_bytes <= 32 * 1024 * 1024:
            raise ValueError('Invalid cache limits')
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._items = OrderedDict()
        self.bytes = self.hits = self.misses = 0

    def refs(self, data, text, path, parser):
        key = (path, sha256(data).digest())
        if key in self._items:
            self.hits += 1
            self._items.move_to_end(key)
            return self._items[key][0]
        self.misses += 1
        result = tuple(parser(text, path))
        size = 256 + len(path.encode('utf-8')) * 4 + sum(80 + len(r.encode('utf-8')) * 4 for r in result)
        if size <= self.max_bytes:
            while self._items and (len(self._items) >= self.max_entries or self.bytes + size > self.max_bytes):
                _, (_, old_size) = self._items.popitem(last=False)
                self.bytes -= old_size
            self._items[key] = (result, size)
            self.bytes += size
        return result

    def stats(self):
        return {'hits': self.hits, 'misses': self.misses, 'entries': len(self._items), 'estimated_bytes': self.bytes}

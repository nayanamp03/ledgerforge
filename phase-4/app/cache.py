"""A tiny in-process TTL cache for one expensive report (Task 18).

Safe by construction: the cache key contains a *fingerprint of the ledger* (entry count, newest entry id, total debits).
The moment anything is posted, the fingerprint changes, the old key is never asked for again, and the report is
recomputed. So a cached report can never show stale books; the TTL only bounds memory."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .config import settings


class TTLCache:
    def __init__(self, ttl_seconds: float, max_items: int = 256):
        self.ttl, self.max_items = ttl_seconds, max_items
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get_or_compute(self, key: Any, compute: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit and now - hit[0] < self.ttl:
                self.hits += 1
                return hit[1]
        value = compute()
        with self._lock:
            self.misses += 1
            if len(self._data) >= self.max_items:
                self._data.pop(next(iter(self._data)))
            self._data[key] = (time.monotonic(), value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = 0


report_cache = TTLCache(settings.cache_ttl_seconds)

"""TTL cache that keeps serving the last good value when a source goes down."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple


class TTLCache:
    def __init__(self, default_ttl: float = 30.0, stale_grace: float = 900.0) -> None:
        self.default_ttl = default_ttl
        self.stale_grace = stale_grace
        self._entries: Dict[str, Tuple[float, Any]] = {}
        self._locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def peek(self, key: str) -> Tuple[Optional[Any], float]:
        with self._guard:
            entry = self._entries.get(key)
        if entry is None:
            return None, float("inf")
        stored_at, value = entry
        return value, time.time() - stored_at

    def put(self, key: str, value: Any) -> None:
        with self._guard:
            self._entries[key] = (time.time(), value)

    def get_or_load(
        self,
        key: str,
        loader: Callable[[], Any],
        ttl: Optional[float] = None,
    ) -> Tuple[Any, bool]:
        """Returns (value, stale). Stale means the loader failed and this is old data."""
        ttl = self.default_ttl if ttl is None else ttl

        value, age = self.peek(key)
        if value is not None and age < ttl:
            return value, False

        with self._lock_for(key):
            value, age = self.peek(key)
            if value is not None and age < ttl:
                return value, False
            try:
                fresh = loader()
            except Exception:
                value, age = self.peek(key)
                if value is not None and age < self.stale_grace:
                    return value, True
                raise
            self.put(key, fresh)
            return fresh, False

    def invalidate(self, prefix: str = "") -> None:
        with self._guard:
            if not prefix:
                self._entries.clear()
                return
            for key in [k for k in self._entries if k.startswith(prefix)]:
                self._entries.pop(key, None)

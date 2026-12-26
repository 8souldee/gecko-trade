"""
Gecko Trade — Lightweight Thread-Safe TTL Cache with Telemetry.
Reduces upstream Yahoo / Binance Vision / NSE / RSS calls and speeds up multi-device clients.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional, Tuple


class TTLCache:
    def __init__(self, max_items: int = 512) -> None:
        self.max_items = max_items
        self._store: Dict[str, Tuple[float, float, Any]] = {}  # key -> (expires_at, stored_at, value)
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def get(self, key: str, allow_stale: bool = False) -> Tuple[Optional[Any], bool, float]:
        """Returns (value, is_stale, age_seconds). Returns (None, False, 0.0) on miss."""
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if not entry:
                self.misses += 1
                return None, False, 0.0
            exp, stored, val = entry
            age = max(0.0, now - stored)
            if now <= exp:
                self.hits += 1
                return val, False, age
            if allow_stale:
                self.hits += 1
                return val, True, age
            del self._store[key]
            self.misses += 1
            return None, False, 0.0

    def set(self, key: str, value: Any, ttl_sec: float) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._store) >= self.max_items and key not in self._store:
                oldest_key = min(self._store, key=lambda k: self._store[k][1])
                del self._store[oldest_key]
                self.evictions += 1
            self._store[key] = (now + max(1.0, ttl_sec), now, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            active = sum(1 for exp, _, _ in self._store.values() if now <= exp)
            total = self.hits + self.misses
            return {
                "entries": len(self._store),
                "active_entries": active,
                "max_items": self.max_items,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate_pct": round((self.hits / total) * 100.0, 1) if total else 0.0,
                "evictions": self.evictions,
            }

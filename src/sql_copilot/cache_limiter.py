"""Thread-safe TTL query cache and sliding-window rate limiter."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass
class _CacheEntry[T]:
    value: T
    expires_at: float


class TTLQueryCache[T]:
    """In-memory thread-safe LRU-bounded TTL cache for query results."""

    def __init__(self, ttl_seconds: float = 300.0, max_entries: int = 256) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._store: dict[str, _CacheEntry[T]] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> T | None:
        """Return cached value if present and unexpired, else None."""
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self.misses += 1
                return None
            if now >= entry.expires_at:
                del self._store[key]
                self.misses += 1
                return None
            self.hits += 1
            return entry.value

    def set(self, key: str, value: T) -> None:
        """Store a value with TTL, evicting oldest entry if capacity is reached."""
        now = time.monotonic()
        with self._lock:
            if len(self._store) >= self._max_entries and key not in self._store:
                oldest_key = min(self._store, key=lambda k: self._store[k].expires_at)
                del self._store[oldest_key]
            self._store[key] = _CacheEntry(value=value, expires_at=now + self._ttl)

    def invalidate_prefix(self, prefix: str) -> None:
        """Remove all cached keys starting with `prefix` (e.g., on schema change)."""
        with self._lock:
            keys = [k for k in self._store if k.startswith(prefix)]
            for k in keys:
                del self._store[k]

    def clear(self) -> None:
        """Clear all entries and reset telemetry."""
        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0


class SlidingWindowRateLimiter:
    """Thread-safe per-session sliding-window rate limiter."""

    def __init__(self, max_requests: int = 30, window_seconds: float = 60.0) -> None:
        self._max_requests = max_requests
        self._window = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self._window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def allow(self, key: str) -> tuple[bool, int]:
        """Check and record a request for `key`.

        Returns:
            Tuple of `(allowed, remaining_requests_in_window)`.
        """
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            self._prune(bucket, now)
            if len(bucket) >= self._max_requests:
                return False, 0
            bucket.append(now)
            return True, self._max_requests - len(bucket)

    def remaining(self, key: str) -> int:
        """Return remaining allowed requests for `key` without consuming quota."""
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return self._max_requests
            self._prune(bucket, now)
            return max(0, self._max_requests - len(bucket))

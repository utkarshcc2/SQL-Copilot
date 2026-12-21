"""Tests for TTLQueryCache and SlidingWindowRateLimiter."""

from __future__ import annotations

import time

from sql_copilot.cache_limiter import SlidingWindowRateLimiter, TTLQueryCache


class TestTTLQueryCache:
    def test_set_get_and_hit_miss_counters(self) -> None:
        cache: TTLQueryCache[str] = TTLQueryCache(ttl_seconds=10.0, max_entries=10)
        assert cache.get("k1") is None
        cache.set("k1", "v1")
        assert cache.get("k1") == "v1"
        assert cache.hits == 1
        assert cache.misses == 1

    def test_expires_entries_after_ttl(self) -> None:
        cache: TTLQueryCache[str] = TTLQueryCache(ttl_seconds=0.05, max_entries=10)
        cache.set("k1", "v1")
        time.sleep(0.08)
        assert cache.get("k1") is None

    def test_evicts_oldest_when_capacity_reached(self) -> None:
        cache: TTLQueryCache[int] = TTLQueryCache(ttl_seconds=10.0, max_entries=2)
        cache.set("a", 1)
        time.sleep(0.01)
        cache.set("b", 2)
        cache.set("c", 3)
        assert cache.get("a") is None
        assert cache.get("b") == 2
        assert cache.get("c") == 3

    def test_invalidate_prefix_and_clear(self) -> None:
        cache: TTLQueryCache[str] = TTLQueryCache(ttl_seconds=10.0, max_entries=10)
        cache.set("s1::q1", "r1")
        cache.set("s1::q2", "r2")
        cache.set("s2::q1", "r3")
        cache.invalidate_prefix("s1::")
        assert cache.get("s1::q1") is None
        assert cache.get("s2::q1") == "r3"
        cache.clear()
        assert cache.hits == 0
        assert cache.misses == 0
        assert cache.get("s2::q1") is None


class TestSlidingWindowRateLimiter:
    def test_allows_up_to_limit_then_blocks(self) -> None:
        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=0.2)
        allowed1, rem1 = limiter.allow("sess1")
        allowed2, rem2 = limiter.allow("sess1")
        allowed3, rem3 = limiter.allow("sess1")
        assert (allowed1, rem1) == (True, 1)
        assert (allowed2, rem2) == (True, 0)
        assert (allowed3, rem3) == (False, 0)
        assert limiter.remaining("sess1") == 0

    def test_window_resets_after_expiry(self) -> None:
        limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=0.05)
        assert limiter.allow("sess1")[0] is True
        assert limiter.allow("sess1")[0] is False
        time.sleep(0.08)
        assert limiter.remaining("sess1") == 1
        assert limiter.allow("sess1")[0] is True

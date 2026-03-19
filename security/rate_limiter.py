"""
In-memory sliding-window rate limiter.
No Redis required — works out of the box.
Two separate limiters:
  - Per-IP:     blocks individual abusive IPs
  - Global:     caps total requests to protect Claude CLI budget
"""
from __future__ import annotations
import time
import asyncio
import logging
from collections import defaultdict, deque

logger = logging.getLogger(__name__)


class SlidingWindowLimiter:
    """
    Sliding window rate limiter.
    Tracks request timestamps per key within a rolling time window.
    Thread-safe via asyncio.Lock.
    """

    _MAX_TRACKED_IPS = 10_000  # prevent unbounded memory growth under DDoS

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def is_allowed(self, key: str) -> tuple[bool, int]:
        """
        Returns (allowed, retry_after_seconds).
        retry_after_seconds is 0 when allowed.
        """
        async with self._lock:
            now = time.monotonic()
            cutoff = now - self._window
            bucket = self._buckets[key]

            # Evict expired timestamps
            while bucket and bucket[0] < cutoff:
                bucket.popleft()

            if len(bucket) >= self._max:
                retry_after = int(bucket[0] - cutoff) + 1
                return False, retry_after

            # Drop oldest IPs if table is too large (DDoS protection)
            if key not in self._buckets and len(self._buckets) >= self._MAX_TRACKED_IPS:
                return False, self._window

            bucket.append(now)
            return True, 0

    async def cleanup_old_keys(self) -> None:
        """Remove keys with no recent requests to prevent memory leak."""
        async with self._lock:
            now = time.monotonic()
            cutoff = now - self._window
            stale = [k for k, v in self._buckets.items() if not v or v[-1] < cutoff]
            for k in stale:
                del self._buckets[k]
        if stale:
            logger.debug("Rate limiter: cleaned %d stale keys", len(stale))


# ── Singleton limiters (imported by middleware) ───────────────────────────────

# Per-IP: max 30 requests per 60 seconds
ip_limiter = SlidingWindowLimiter(max_requests=30, window_seconds=60)

# Webhook-specific per-IP: max 10 per 60s (one per bar close is plenty)
webhook_ip_limiter = SlidingWindowLimiter(max_requests=10, window_seconds=60)

# Global: max 200 requests per 60s (protects Claude CLI budget)
global_limiter = SlidingWindowLimiter(max_requests=200, window_seconds=60)

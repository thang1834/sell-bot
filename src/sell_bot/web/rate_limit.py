"""Bounded in-process fixed-window rate limiter for HTTP API keys.

Buckets are keyed by the SHA-256 digest of the presented credential, so raw
key fragments are not retained in memory. Expired windows are pruned when the
window rolls over and the number of buckets is capped: a flood of unique
invalid keys therefore cannot grow process memory without bound. When the
cap is reached, previously unseen buckets are rejected for the rest of that
minute while already tracked buckets keep their normal allowance.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable

DEFAULT_MAX_BUCKETS = 10_000


class FixedWindowRateLimiter:
    """Allow at most ``per_minute`` requests per key in each clock minute."""

    def __init__(
        self,
        per_minute: int,
        *,
        max_buckets: int = DEFAULT_MAX_BUCKETS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._limit = max(1, per_minute)
        self._max_buckets = max(1, max_buckets)
        self._clock = clock
        self._windows: dict[str, tuple[int, int]] = {}
        self._pruned_window: int | None = None

    def __len__(self) -> int:
        return len(self._windows)

    def allow(self, key: str) -> bool:
        window = int(self._clock()) // 60
        if self._pruned_window != window:
            self._windows = {
                bucket: state
                for bucket, state in self._windows.items()
                if state[0] == window
            }
            self._pruned_window = window

        bucket = hashlib.sha256(key.encode("utf-8")).hexdigest()
        current = self._windows.get(bucket)
        if current is None:
            if len(self._windows) >= self._max_buckets:
                return False
            count = 1
        else:
            count = current[1] + 1
        self._windows[bucket] = (window, count)
        return count <= self._limit


__all__ = ["DEFAULT_MAX_BUCKETS", "FixedWindowRateLimiter"]

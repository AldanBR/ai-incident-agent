"""In-memory idempotency for alert notifications (DynamoDB conditional writes in phase 2)."""

from __future__ import annotations

import time
from collections.abc import Callable


class Deduplicator:
    def __init__(self, ttl_seconds: int, clock: Callable[[], float] = time.monotonic):
        self._ttl = ttl_seconds
        self._clock = clock
        self._seen: dict[str, float] = {}

    def first_time(self, key: str) -> bool:
        """Record `key`; return False if it was already seen within the TTL."""
        now = self._clock()
        self._seen = {k: t for k, t in self._seen.items() if now - t < self._ttl}
        if key in self._seen:
            return False
        self._seen[key] = now
        return True

    def forget(self, key: str) -> None:
        """Release `key` so a retry of a failed attempt is processed again."""
        self._seen = {k: t for k, t in self._seen.items() if k != key}

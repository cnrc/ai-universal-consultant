"""Простой потокобезопасный in-memory rate limiter (sliding window).

Используется как прикладной уровень защиты webhook в дополнение к nginx
limit_req. Для одного backend-инстанса достаточно; при нескольких инстансах
nginx ограничивает по IP, а лимиты по пользователю действуют на инстанс.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Optional


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float = 60.0,
        now: Optional[float] = None,
    ) -> bool:
        if limit <= 0:
            return False
        current = time.monotonic() if now is None else now
        cutoff = current - window_seconds
        with self._lock:
            bucket = self._events.get(key)
            if bucket is None:
                bucket = deque()
                self._events[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(current)
            if len(self._events) > 10_000:
                self._prune_locked(cutoff)
            return True

    def _prune_locked(self, cutoff: float) -> None:
        stale = [
            key
            for key, bucket in self._events.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for key in stale:
            del self._events[key]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


webhook_rate_limiter = SlidingWindowRateLimiter()

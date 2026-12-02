from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request


class SlidingWindowLimiter:
    """Simple in-memory sliding window limiter (single process)."""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(status_code=429, detail="尝试过于频繁，请稍后再试")
            q.append(now)


# login/register: 20 attempts / 10 minutes per client IP
auth_limiter = SlidingWindowLimiter(limit=20, window_seconds=600)


def client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "-"

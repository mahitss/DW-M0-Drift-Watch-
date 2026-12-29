"""Startup configuration and per-process HTTP admission controls."""

import hmac
import math
import os
from collections import deque
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request


class SlidingWindow:
    """Count admitted requests per peer over the last 60 seconds."""

    def __init__(self, limit: int):
        if limit <= 0:
            raise ValueError("DRIFTWATCH_RATE_LIMIT_PER_MIN must be positive")
        self.limit = limit
        self.clients: dict[str, deque[float]] = {}
        self.lock = Lock()
        self.cleanup_at = 0.0

    def admit(self, peer: str) -> None:
        with self.lock:
            now = monotonic()
            if now >= self.cleanup_at:
                self.clients = {k: q for k, q in self.clients.items() if q[-1] > now - 60}
                self.cleanup_at = now + 60
            hits = self.clients.setdefault(peer, deque())
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= self.limit:
                delay = max(1, math.ceil(hits[0] + 60 - now))
                raise HTTPException(429, "Monitoring rate exceeded", headers={"Retry-After": str(delay)})
            hits.append(now)


class Access:
    """Read the shared secret once. An explicitly blank key is invalid."""

    def __init__(self):
        key = os.getenv("DRIFTWATCH_API_KEY")
        if key is not None and (not key or not key.isascii() or not key.isprintable() or key.strip() != key):
            raise ValueError("DRIFTWATCH_API_KEY must contain printable ASCII without outer spaces")
        self._key = key.encode() if key else None
        self.limiter = SlidingWindow(int(os.getenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", "30")))

    @property
    def enabled(self) -> bool:
        return self._key is not None

    def check(self, request: Request) -> None:
        if self._key is not None:
            values = request.headers.getlist("x-api-key")
            if not values:
                raise HTTPException(401, "API key required", headers={"WWW-Authenticate": "ApiKey"})
            if len(values) != 1 or not hmac.compare_digest(values[0].encode(), self._key):
                raise HTTPException(403, "Invalid API key")
        if request.method == "POST" and request.url.path in {"/monitor/run", "/monitor/upload", "/monitor/compare"}:
            self.limiter.admit(request.client.host if request.client else "unknown")

"""Startup configuration and per-process HTTP admission controls."""

import hmac
import math
import os
from collections import deque
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request
from starlette.routing import get_route_path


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


INGEST = {"/monitor/run", "/monitor/upload", "/monitor/compare", "/monitor/streams"}


class Access:
    """Any configured credential enables authentication for protected routes."""

    def __init__(self):
        self._keys = {}
        for scope, name in (("admin", "DRIFTWATCH_API_KEY"), ("read", "DRIFTWATCH_READ_API_KEY"),
                            ("ingest", "DRIFTWATCH_INGEST_API_KEY")):
            key = os.getenv(name)
            if key is None:
                continue
            if not key or not key.isascii() or not key.isprintable() or key.strip() != key:
                raise ValueError(f"{name} must contain printable ASCII without outer spaces")
            if key.encode() in self._keys.values():
                raise ValueError("API keys must be distinct across scopes")
            self._keys[scope] = key.encode()
        self.limiter = SlidingWindow(int(os.getenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", "30")))

    @property
    def enabled(self) -> bool:
        return bool(self._keys)

    def check(self, request: Request) -> None:
        path = get_route_path(request.scope)
        ingest = request.method == "POST" and path in INGEST
        if self.enabled:
            values = request.headers.getlist("x-api-key")
            if not values:
                raise HTTPException(401, "API key required", headers={"WWW-Authenticate": "ApiKey"})
            supplied = values[0].encode()
            matches = [scope for scope, key in self._keys.items()
                       if hmac.compare_digest(supplied, key)]
            if len(values) != 1 or not matches:
                raise HTTPException(403, "Invalid API key")
            scope = matches[0]
            readable = request.method == "GET" and not path.startswith("/webhooks/")
            if (scope == "read" and not readable) or (scope == "ingest" and not ingest):
                raise HTTPException(403, "Insufficient scope")
        if ingest:
            self.limiter.admit(request.client.host if request.client else "unknown")

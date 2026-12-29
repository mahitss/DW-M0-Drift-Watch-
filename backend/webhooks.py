"""Durable post-commit delivery. Never log the destination or body."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket

import httpx
from sqlalchemy.engine import Engine

from . import db

logger = logging.getLogger("driftwatch.webhooks")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
TIMEOUT = 5.0


def allowed(address: str, local: bool) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif (ip.sixtofour or ip.teredo or ip.is_site_local
              or ip in ipaddress.ip_network("64:ff9b::/96")
              or ip in ipaddress.ip_network("64:ff9b:1::/48")):
            return False
    if str(ip) in {"168.63.129.16", "100.100.100.200", "fd00:ec2::254"}:
        return False
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return local and ip.is_loopback
    return ip.is_global or (local and (ip.is_loopback or ip.is_private))


async def destination(url: httpx.URL, local: bool) -> httpx.URL:
    records = await asyncio.get_running_loop().getaddrinfo(
        url.host, url.port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM)
    addresses = [record[4][0] for record in records]
    if not addresses or not all(allowed(address, local) for address in addresses):
        raise ValueError("Blocked address")
    # Connect to a vetted numeric address, even if the DNS answer later changes.
    return url.copy_with(host=addresses[0])


def failure(run_id, reason):
    logger.warning(json.dumps({"event": "webhook_failure", "run_id": run_id, "reason": reason}))


class Dispatcher:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine
        self.pending = set()
        self.worker = None
        self.stop = asyncio.Event()
        self.local = os.getenv("DRIFTWATCH_ALLOW_INSECURE_WEBHOOK", "").lower() == "true"
        self.secret = os.getenv("DRIFTWATCH_WEBHOOK_SECRET", "").encode()
        self.url = None
        raw = os.getenv("DRIFTWATCH_ALERT_WEBHOOK_URL")
        if not raw:
            return
        try:
            url = httpx.URL(raw)
            if (url.scheme not in ({"https", "http"} if self.local else {"https"})
                    or not url.host or url.userinfo or url.fragment or "%" in url.host
                    or url.port == 0 or "\\" in raw):
                raise ValueError
            try:
                literal = ipaddress.ip_address(url.host)
            except ValueError:
                literal = None
            if literal and not allowed(str(literal), self.local):
                raise ValueError
            self.url = url
        except (ValueError, httpx.InvalidURL):
            failure(None, "invalid_destination")

    def start(self):
        if os.getenv("DRIFTWATCH_WEBHOOK_RETRY_WORKER", "false").lower() != "true":
            return
        interval = int(os.getenv("DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS", "15"))
        if interval < 5:
            raise ValueError("DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS must be at least 5")
        if self.url is not None and self.worker is None:
            self.worker = asyncio.create_task(self._poll(interval), name="webhook-retries")

    async def _poll(self, interval: int):
        while not self.stop.is_set():
            try:
                await self.retry()
            except Exception:
                failure(None, "retry_poll_failed")
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    def notify(self, run):
        if self.url is not None and run.decision.level in {"WARNING", "CRITICAL"}:
            self._schedule(run.id)

    def _schedule(self, key):
        if len(self.pending) >= 16:
            return None  # Unclaimed work stays due.
        task = asyncio.create_task(self._deliver(key))
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        return task

    async def retry(self) -> int:
        if self.url is None:
            return 0
        keys = await asyncio.to_thread(db.due, self.engine)
        tasks = [task for key in keys if (task := self._schedule(key))]
        results = await asyncio.gather(*tasks)
        processed = sum(status is not None for status in results)
        logger.info(json.dumps(dict(event="webhook_retry", processed=processed,
                                    delivered=results.count("DELIVERED"),
                                    pending=results.count("PENDING"),
                                    exhausted=results.count("EXHAUSTED"))))
        return processed

    async def close(self):
        self.stop.set()
        if self.worker is not None:
            await self.worker
        if self.pending:
            await asyncio.gather(*self.pending, return_exceptions=True)

    async def _deliver(self, key) -> str | None:
        try:
            claimed = await asyncio.to_thread(db.claim, self.engine, key)
            if claimed is None:
                return None
            run, attempt = claimed
            code = error = None
            try:
                code = await asyncio.wait_for(self._send(run), timeout=TIMEOUT)
                if not 200 <= code < 300:
                    error = f"http_{code}"
            except (TimeoutError, httpx.TimeoutException):
                error = "timeout"
            except Exception:
                error = "delivery_failed"
            if error:
                failure(key, error)
            return await asyncio.to_thread(db.finish, self.engine, key, attempt, code, error)
        except Exception:
            # Never expose SQL parameters, receiver details or transport exceptions.
            failure(key, "queue_error")
            return None

    async def _send(self, run):
        target = await destination(self.url, self.local)
        body = json.dumps(dict(run_id=run.id, created_at=run.created_at, status=run.status,
                               level=run.decision.level, reasons=run.decision.reasons),
                          separators=(",", ":"), sort_keys=True).encode()
        headers = {"Host": self.url.netloc.decode("ascii"), "Content-Type": "application/json"}
        if self.secret:
            headers["X-DriftWatch-Signature"] = hmac.new(self.secret, body, hashlib.sha256).hexdigest()
        # A single transport call has no redirects, proxy discovery or client URL logging.
        req = httpx.Request("POST", target, headers=headers, content=body,
                            extensions={"sni_hostname": self.url.raw_host.decode("ascii"),
                                        "timeout": httpx.Timeout(TIMEOUT).as_dict()})
        async with httpx.AsyncHTTPTransport(trust_env=False, retries=0) as transport:
            response = await transport.handle_async_request(req)
            await response.aclose()
            return response.status_code

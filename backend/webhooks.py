"""Best-effort, post-commit alert delivery. Never log the destination or body."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket

import httpx

logger = logging.getLogger("driftwatch.webhooks")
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
    def __init__(self):
        self.pending = set()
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

    def notify(self, run):
        if self.url is None or run.decision.level not in {"WARNING", "CRITICAL"}:
            return
        if len(self.pending) >= 16:
            failure(run.id, "capacity")
            return
        task = asyncio.create_task(self._deliver(run))
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    async def close(self):
        if self.pending:
            await asyncio.gather(*self.pending, return_exceptions=True)

    async def _deliver(self, run):
        try:
            status = await asyncio.wait_for(self._send(run), timeout=TIMEOUT)
            if not 200 <= status < 300:
                failure(run.id, f"http_{status}")
        except Exception as exc:
            failure(run.id, type(exc).__name__)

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

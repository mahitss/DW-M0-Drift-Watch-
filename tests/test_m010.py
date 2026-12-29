import asyncio
import hashlib
import hmac
import json
import socket
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import webhooks
from backend.app import app

PATH = "/monitor/compare"
URL = "DRIFTWATCH_ALERT_WEBHOOK_URL"
SECRET = "DRIFTWATCH_WEBHOOK_SECRET"
LOCAL = "DRIFTWATCH_ALLOW_INSECURE_WEBHOOK"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "pair.db").as_posix())
    for name in (URL, SECRET, LOCAL, "DRIFTWATCH_API_KEY", "DRIFTWATCH_RATE_LIMIT_PER_MIN"):
        monkeypatch.delenv(name, raising=False)


def pair(c, a, b):
    return c.post(PATH, files={"current_file": ("b.csv", b, "text/csv"),
                               "reference_file": ("a.csv", a, "text/csv")})


def sample(offset=0, n=220):
    return ("temp,id,only" + str(offset) + "\n" + "".join(
        f"{i + offset},row-marker-{i},1\n" for i in range(n))).encode()


@pytest.mark.parametrize("offset,n,status", [(500, 220, "DRIFT"), (0, 220, "NO_DRIFT"),
                                              (0, 199, "INSUFFICIENT_EVIDENCE")])
def test_pair(tmp_path, offset, n, status):
    with TestClient(app) as c:
        assert c.get("/health").json()["webhook_enabled"] is False
        result = pair(c, sample(), sample(offset, n))
        assert result.status_code == 200, result.text
        run = result.json()
        assert run["status"] == status and run["source_type"] == "custom_pair"
        assert run["model_b_status"] == "UNAVAILABLE_CUSTOM_PAIR" and not run["labeled_mode"]
        assert run["metrics"]["scored_count"] == n
        assert run["metrics"]["range_error_count"] == 0
        assert c.get("/risk/latest").json()["probability"] is None
        assert c.get("/monitor/runs").json()["items"] == [run]
        features = c.get("/drift/features/1").json()
        assert {f["name"] for f in features} == ({"temp"} if offset else {"temp", "only0"})
        assert (features[0]["q_value"] is None) == (n < 200)
    with sqlite3.connect(tmp_path / "pair.db") as conn:
        dump = "\n".join(conn.iterdump())
        assert "row-marker" not in dump and "a.csv" not in dump and "b.csv" not in dump


@pytest.mark.parametrize("bad", [b"", b"temp\n\xff", b"temp\n1,2", b"z\n1", b"temp\ntext",
                                 b"temp,CNT\n1,2", b"temp,registered\n1,2",
                                 b"temp,casual\n1,2", b"temp,instant\n1,2"])
def test_pair_guards(bad):
    with TestClient(app) as c:
        assert pair(c, bad, sample()).status_code == 422
        assert pair(c, sample(), bad).status_code == 422
        assert c.get("/monitor/runs").json()["total"] == 0


def test_size_and_transport():
    big = b"x" * (5 * 1024**2 + 1)
    with TestClient(app) as c:
        assert pair(c, big, sample()).status_code == 413
        assert pair(c, sample(), big).status_code == 413
        for name, mime in [("a.exe", "text/csv"), ("a.csv", "text/plain")]:
            files = {"reference_file": (name, sample(), mime), "current_file": ("b.csv", sample(), "text/csv")}
            assert c.post(PATH, files=files).status_code == 422


def test_auth_limit(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "example")
    monkeypatch.setenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", "1")
    with TestClient(app) as c:
        assert pair(c, sample(), sample()).status_code == 401
        c.headers["X-API-Key"] = "example"
        assert pair(c, sample(), sample()).status_code == 200
        assert c.post("/monitor/run", json={"batch": []}).status_code == 429
        assert pair(c, sample(), sample()).status_code == 429


def test_missing_and_untrusted_header(tmp_path):
    data = b"<x>|,other\n1.2345678912,\n,2\n" + b"1,\n,2\n" * 205
    with TestClient(app) as client:
        run = pair(client, data, data).json()
        assert run["metrics"]["anomaly_count"] is None
        assert run["metrics"]["scored_count"] == 0
        md = client.get("/monitor/runs/1/report").text
        assert "<x>" not in md and "&#124;" in md
    with sqlite3.connect(tmp_path / "pair.db") as conn:
        assert "1.2345678912" not in "\n".join(conn.iterdump())


def test_local_opt_in_nonblocking(monkeypatch):
    received, release = Event(), Event()
    calls = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((body, self.headers["X-DriftWatch-Signature"]))
            received.set()
            release.wait(4)
            self.send_response(204)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv(URL, f"http://127.0.0.1:{server.server_port}/notify")
        monkeypatch.setenv(SECRET, "local-test")
        assert webhooks.Dispatcher().url is None
        monkeypatch.setenv(LOCAL, "true")
        try:
            with TestClient(app) as client:
                data = b"x,y\n" + b"1,\n,1\n" * 205
                result = pair(client, data, data)
                assert result.status_code == 200
                assert result.json()["decision"]["level"] == "CRITICAL"
                assert received.wait(3)
                assert app.state.hooks.pending
                release.set()
        finally:
            release.set()
            server.shutdown()
            thread.join()
    body, signature = calls[0]
    assert json.loads(body)["level"] == "CRITICAL"
    assert signature == hmac.new(b"local-test", body, hashlib.sha256).hexdigest()


@pytest.mark.parametrize("url", ["file:///etc/test", "ftp://example.org", "http://example.org",
                                 "https://127.0.0.1", "https://169.254.169.254", "https://[::1]",
                                 "https://10.0.0.1", "https://172.16.4.5", "https://192.168.1.1",
                                 "https://[::ffff:127.0.0.1]"])
def test_blocked(monkeypatch, url):
    monkeypatch.setenv(URL, url)
    assert webhooks.Dispatcher().url is None


def test_mixed_dns(monkeypatch):
    async def check():
        async def resolve(*args, **kwargs):
            return [(None, None, None, None, (ip, 443)) for ip in ["8.8.8.8", "10.1.2.3"]]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        with pytest.raises(ValueError):
            await webhooks.destination(httpx.URL("https://hooks.example"), False)
    asyncio.run(check())


@pytest.mark.parametrize("outcome", [204, 302, 500, "timeout"])
def test_dispatch(monkeypatch, caplog, outcome):
    monkeypatch.setenv(URL, "https://hooks.example/private-token")
    monkeypatch.setenv(SECRET, "test-signing-value")
    calls = []

    def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]

    async def send(self, request):
        calls.append(request)
        if outcome == "timeout":
            raise httpx.ReadTimeout("private-token")
        return httpx.Response(outcome, headers={"location": "https://example.org"})

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    with TestClient(app) as c:
        assert c.get("/health").json()["webhook_enabled"]
        assert "private-token" not in c.get("/health").text
        original = app.state.monitor.evaluate

        def evaluate(req, source, state):
            payload, state, details = original(req, source, state)
            payload["decision"]["level"] = req.stream
            return payload, state, details

        monkeypatch.setattr(app.state.monitor, "evaluate", evaluate)
        for level in ["NORMAL", "INFO", "WARNING", "CRITICAL", "RECOVERY", "INSUFFICIENT_EVIDENCE"]:
            assert c.post("/monitor/run", json={"stream": level, "batch": []}).status_code == 200
        assert c.get("/monitor/runs").json()["total"] == 6
    assert sorted(json.loads(r.content)["level"] for r in calls) == ["CRITICAL", "WARNING"]
    for r in calls:
        assert r.url.host == "8.8.8.8" and r.headers["host"] == "hooks.example"
        assert r.extensions["sni_hostname"] == "hooks.example"
        assert max(r.extensions["timeout"].values()) <= 5
        signature = hmac.new(b"test-signing-value", r.content, hashlib.sha256).hexdigest()
        assert r.headers["X-DriftWatch-Signature"] == signature
    assert ("webhook_failure" in caplog.text) == (outcome != 204)
    assert "private-token" not in caplog.text and "test-signing-value" not in caplog.text

"""Admission, privacy, readiness and bounded-history contracts."""

import json
import logging
import secrets
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from backend import auth, service
from backend.app import app


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.delenv("DRIFTWATCH_API_KEY", raising=False)
    monkeypatch.delenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", raising=False)


def test_protected_operations(monkeypatch):
    key = secrets.token_hex()
    monkeypatch.setenv("DRIFTWATCH_API_KEY", key)
    headers = {"X-API-Key": key}
    with TestClient(app) as c:
        assert c.get("/health").json()["auth_enabled"]
        for route in ["/models", "/monitor/runs", "/alerts", "/risk/latest", "/drift/features/1"]:
            assert c.get(route).status_code == 401
        for route in ["/monitor/run", "/alerts/1/resolve"]:
            assert c.post(route).status_code == 401
            assert c.post(route, headers={"X-API-Key": "wrong"}).status_code == 403
            assert c.post(route, headers=headers, json={"batch": []}).status_code == 200
        assert c.get("/alerts", headers=headers).json()["items"][0]["resolved_at"]
        assert c.get("/models", headers=[("X-API-Key", key)] * 2).status_code == 403


def test_no_key(caplog):
    with TestClient(app) as c:
        assert not c.get("/health").json()["auth_enabled"]
        assert c.post("/monitor/run", json={"batch": []}).status_code == 200
    assert "authentication disabled" in caplog.text


def test_blank_key_fails_closed(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "")
    with pytest.raises(ValueError):
        auth.Access()


def test_limit(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", "1")
    with TestClient(app) as c:
        assert c.post("/monitor/run", json={"batch": []}).status_code == 200
        denied = c.post("/monitor/run", json={"batch": []}, headers={"X-Forwarded-For": "other"})
        assert denied.status_code == 429 and 1 <= int(denied.headers["Retry-After"]) <= 60
        assert denied.headers["X-Request-ID"]
        assert c.get("/monitor/runs").json()["total"] == 1


def test_window_boundary(monkeypatch):
    limiter = auth.SlidingWindow(1)
    clock = iter([0., 1., 59.9, 60.])
    monkeypatch.setattr(auth, "monotonic", lambda: next(clock))
    limiter.admit("first")
    limiter.admit("second")
    with pytest.raises(HTTPException) as caught:
        limiter.admit("first")
    assert caught.value.headers["Retry-After"] == "1"
    limiter.admit("first")


@pytest.mark.parametrize("path", ["/alerts", "/monitor/runs"])
def test_pages(path):
    with TestClient(app) as c:
        for _ in range(3):
            assert c.post("/monitor/run", json={"batch": []}).status_code == 200
        full = c.get(path).json()
        assert full["limit"] == 50 and full["offset"] == 0
        page = c.get(path + "?limit=1&offset=1").json()
        assert page == dict(items=full["items"][1:2], total=3, limit=1, offset=1)
        assert c.get(path + "?offset=3").json()["items"] == []
        for query in ["limit=0", "limit=201", "offset=-1"]:
            assert c.get(path + "?" + query).status_code == 422


def test_log_privacy_and_ids(monkeypatch, caplog):
    secret, payload = secrets.token_hex(), secrets.token_hex(10)
    monkeypatch.setenv("DRIFTWATCH_API_KEY", secret)
    caplog.set_level(logging.INFO, logger="driftwatch.http")
    with TestClient(app) as c:
        headers = {"X-API-Key": secret, "X-Request-ID": secret}
        responses = [c.post("/monitor/run", headers=headers, json={"stream": payload, "batch": []}),
                     c.get("/alerts"), c.get("/unknown", headers=headers),
                     c.post("/monitor/run", headers=headers, json={})]
        monkeypatch.setattr(service, "health", lambda *_: 1 / 0)
        responses.append(c.get("/health"))
    assert [r.status_code for r in responses] == [200, 401, 404, 422, 500]
    ids = [r.headers["X-Request-ID"] for r in responses]
    assert len(set(ids)) == len(ids) and all(UUID(i).version == 4 for i in ids)
    lines = [json.loads(r.message) for r in caplog.records if r.name == "driftwatch.http"]
    assert [line["request_id"] for line in lines] == ids
    assert all(set(line) == {"timestamp", "method", "path", "status_code", "latency_ms",
                             "request_id"} for line in lines)
    assert secret not in caplog.text and payload not in caplog.text


def test_readiness(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "ART", tmp_path)
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/ready").status_code == 503

        def unavailable():
            raise SQLAlchemyError("connection failed")

        monkeypatch.setattr(app.state.db, "connect", unavailable)
        assert not c.get("/ready").json()["database"]
        assert c.get("/health").status_code == 200

"""Operational metrics, scoped admission and durable post-commit delivery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import auth, db, webhooks
from backend.app import app


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "queue.db").as_posix())
    for name in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY", "ALERT_WEBHOOK_URL",
                 "WEBHOOK_SECRET", "ALLOW_INSECURE_WEBHOOK", "RATE_LIMIT_PER_MIN"):
        monkeypatch.delenv("DRIFTWATCH_" + name, raising=False)


def samples(client):
    result = client.get("/metrics")
    assert result.status_code == 200
    assert result.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert "# TYPE driftwatch_requests_total counter\n" in result.text
    assert "# TYPE driftwatch_latest_max_psi gauge\n" in result.text
    assert "private" not in result.text
    return dict(line.split() for line in result.text.splitlines() if not line.startswith("#"))


def test_metrics(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "private-admin")
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        client.headers["X-API-Key"] = "private-admin"
        initial = samples(client)
        assert initial["driftwatch_latest_max_psi"] == "NaN"
        assert initial["driftwatch_monitor_runs_total"] == "0"
        assert initial["driftwatch_webhook_deliveries_total"] == "0"

        def csv(start):
            return ("input.csv", "private_signal\n" + "".join(f"{start+i}\n" for i in range(205)),
                    "text/csv")

        run = client.post("/monitor/compare", files={
            "reference_file": csv(0), "current_file": csv(500)}).raise_for_status().json()
        after = samples(client)
        assert int(after["driftwatch_requests_total"]) == int(initial["driftwatch_requests_total"]) + 2
        assert after["driftwatch_monitor_runs_total"] == after["driftwatch_active_alerts"] == "1"
        assert float(after["driftwatch_latest_max_psi"]) == run["metrics"]["max_psi"]
        assert client.post("/alerts/1/resolve").status_code == 200
        assert samples(client)["driftwatch_active_alerts"] == "0"


@pytest.mark.parametrize("scope", ["read", "ingest", "admin"])
def test_scopes(monkeypatch, scope):
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "read")
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "ingest")
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "admin")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code in (200, 503)
        client.headers["X-API-Key"] = scope
        for path in ("/metrics", "/monitor/runs", "/alerts"):
            assert client.get(path).status_code == (403 if scope == "ingest" else 200)
        for path in ("/monitor/upload", "/monitor/compare"):
            # No multipart body. Allowed callers reach the CSV validator.
            result = client.post(path)
            if scope == "read":
                assert result.status_code == 403
            else:
                assert result.status_code in (400, 415, 422)
        assert client.post("/monitor/run", json={"batch": []}).status_code == (
            403 if scope == "read" else 200)
        expected = 200 if scope == "admin" else 403
        assert client.get("/webhooks/deliveries").status_code == expected
        assert client.post("/webhooks/retry").status_code == expected
        assert client.post("/alerts/1/resolve").status_code == expected


def test_mounted_read_scope(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "reader")
    with TestClient(app, root_path="/api", headers={"X-API-Key": "reader"}) as client:
        assert client.get("/api/metrics").status_code == 200
        assert client.get("/api/webhooks/deliveries").status_code == 403


def test_scoped_only(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "reader")
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"X-API-Key": "reader"}).status_code == 200
        assert client.post("/webhooks/retry", headers={"X-API-Key": "reader"}).status_code == 403


@pytest.mark.parametrize("value", ["", " ", "duplicate", "outer "])
def test_invalid_keys(monkeypatch, value):
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "duplicate")
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", value)
    with pytest.raises(ValueError):
        auth.Access()


def make_due():
    with app.state.db.begin() as conn:
        conn.execute(db.deliveries.update().values(next_retry_at="2000-01-01T00:00:00+00:00"))


@pytest.mark.parametrize("outcome", [200, 503])
def test_durable_retry(monkeypatch, caplog, outcome):
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "private-admin")
    monkeypatch.setenv("DRIFTWATCH_ALERT_WEBHOOK_URL", "https://hooks.example/private-url")
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_SECRET", "private-signature")
    calls = []

    async def send(self, run):
        calls.append(run.id)
        if len(calls) == 1:
            raise RuntimeError("private-url private-signature")
        return outcome

    monkeypatch.setattr(webhooks.Dispatcher, "_send", send)
    headers = {"X-API-Key": "private-admin"}
    with TestClient(app, headers=headers) as client:
        data = b"x,y\n" + b"1,\n,1\n" * 205
        files = {name: ("input.csv", data, "text/csv") for name in ("reference_file", "current_file")}
        result = client.post("/monitor/compare", files=files).raise_for_status().json()
        assert result["decision"]["level"] == "CRITICAL"

    with TestClient(app, headers=headers) as client:
        def delivery():
            page = client.get("/webhooks/deliveries?limit=1").json()
            assert page["total"] == 1
            return page["items"][0]

        def retry():
            return client.post("/webhooks/retry").raise_for_status().json()["attempted"]

        first = delivery()
        assert first["status"] == "PENDING" and first["attempts"] == 1
        assert first["last_error"] == "delivery_failed" and first["max_attempts"] == 3
        assert first["alert_state"] == "CRITICAL"
        assert client.get("/webhooks/deliveries?offset=1").json()["items"] == []
        assert retry() == 0
        make_due()
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(lambda _: retry(), range(2))) == 1
        second = delivery()
        assert second["attempts"] == 2 and second["last_status_code"] == outcome
        if outcome == 503:
            for row, delay in [(first, 30), (second, 60)]:
                assert row["status"] == "PENDING"
                assert (datetime.fromisoformat(row["next_retry_at"]) -
                        datetime.fromisoformat(row["updated_at"])).total_seconds() == delay
            make_due()
            assert retry() == 1
        final = delivery()
        assert final["status"] == ("DELIVERED" if outcome == 200 else "EXHAUSTED")
        assert final["last_error"] == (None if outcome == 200 else "http_503")
        assert final["next_retry_at"] is None and retry() == 0
        assert calls == [result["id"]] * (2 if outcome == 200 else 3)
        assert int(samples(client)["driftwatch_webhook_deliveries_total"]) == len(calls)
        with app.state.db.connect() as conn:
            assert "private" not in str(conn.execute(select(db.deliveries)).all())
    assert "private" not in caplog.text

"""Custom batch contract using an isolated training fixture and real detectors."""
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend import service


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "test.db").as_posix())
    monkeypatch.delenv("DRIFTWATCH_API_KEY", raising=False)
    train = pd.DataFrame({"temp": np.linspace(.1, .7, 500), "hum": np.linspace(.3, .9, 500)})
    monkeypatch.setattr(service.Monitor, "training", property(lambda self: train))
    with TestClient(app) as c:
        yield c


def post(client, data, name="weather.csv", mime="text/csv"):
    return client.post("/monitor/upload", files={"file": (name, data, mime)})


def test_monitor_and_export(client, tmp_path):
    data = b"temp,hum\n0.92673123456,\n" + b".91,.75\n" * 205
    response = post(client, data, "sentinel-name.csv")
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "DRIFT" and run["metrics"]["max_psi"] > 0
    assert not run["labeled_mode"] and run["model_b_status"] == "UNAVAILABLE_CUSTOM_BATCH"
    assert run["risk"]["probability"] is None
    assert run["metrics"]["scored_count"] == 205
    assert run["metrics"]["missing_count"] == 1
    assert client.get("/monitor/runs").json()["items"] == [run]
    path = f"/monitor/runs/{run['id']}/report"
    client.post("/alerts/1/resolve")
    md = client.get(path, params={"format": "md"})
    assert "attachment" in md.headers["content-disposition"]
    for word in ("KS", "PSI", "JS", "Wasserstein", "q-value", "EXPERIMENTAL", run["created_at"]):
        assert word in md.text
    report = client.get(path + "?format=json").json()
    assert report["run"] == run and report["alert"]["resolved_at"]
    assert len(report["features"]) == 2
    assert client.get(path + "?format=html").status_code == 422
    assert client.get("/monitor/runs/999/report").status_code == 404
    with sqlite3.connect(tmp_path / "test.db") as conn:
        sql = "\n".join(conn.iterdump())
        assert "92673123456" not in sql and "sentinel-name" not in sql


def test_small(client):
    run = post(client, b"temp\n" + b".3\n" * 199).json()
    assert run["status"] == "INSUFFICIENT_EVIDENCE"
    assert run["metrics"]["max_psi"] is None


@pytest.mark.parametrize("data", [b"", b"temp\n", b"temp,temp\n1,1", b"temp\n1,2", b"temp\nNaN",
                                  b"temp\n\xff", b'temp\n"1', b"other\n1", b"temp\ninf",
                                  b"temp,cnt\n.3,1", b"instant\n1", b"casual\n1", b"registered\n1"])
def test_invalid(client, data):
    assert post(client, data).status_code == 422
    assert not client.get("/monitor/runs").json()["total"]


def test_transport(client):
    data = b"temp\n.5"
    assert post(client, data, "weather.exe").status_code == 422
    assert post(client, data, mime="text/plain").status_code == 422
    assert post(client, b"x" * (5 * 1024**2 + 1)).status_code == 413
    assert post(client, b"x" * (6 * 1024**2)).status_code == 413
    assert client.post("/monitor/upload", files=[("file", ("a.csv", data, "text/csv"))] * 2).status_code == 422


def test_exact_size_and_chunked_overflow(client):
    size = 5 * 1024**2
    # Pad numeric cells with whitespace, keeping the observation count small.
    row = b"0.3".ljust(8191) + b"\n"
    data = b"temp\n" + row * 639 + row[0:-6] + b"\n"
    assert len(data) == size
    assert post(client, data).status_code == 200
    chunks = (b"x" * 65536 for _ in range(81))
    result = client.post("/monitor/upload", content=chunks,
                         headers={"Content-Type": "multipart/form-data; boundary=abc"})
    assert result.status_code == 413


@pytest.mark.skipif(not all(Path(path).is_file() for path in (
    "data/raw/hour.csv", "artifacts/model_a.joblib", "artifacts/model_b.joblib")),
    reason="Local frozen replay artifacts required")
def test_replay_report(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "replay.db").as_posix())
    monkeypatch.delenv("DRIFTWATCH_API_KEY", raising=False)
    with TestClient(app) as c:
        run = c.post("/monitor/run", json={"scenario": "concept", "window": 5, "labeled_mode": True}).json()
        path = f"/monitor/runs/{run['id']}/report"
        md = c.get(path).text
        assert str(run["risk"]["probability"]) in md and run["risk"]["attributions"]
        assert all(name in md for name in run["risk"]["attributions"])
        assert c.get(path + "?format=json").json()["run"] == run


def test_protected_and_shared_limit(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "test-only")
    monkeypatch.setenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", "1")
    with TestClient(app) as c:
        for headers, code in [({}, 401), ({"X-API-Key": "wrong"}, 403)]:
            c.headers.update(headers)
            assert post(c, b"").status_code == code
            assert c.get("/monitor/runs/1/report").status_code == code
        c.headers.update({"X-API-Key": "test-only"})
        assert post(c, b"").status_code == 422
        assert post(c, b"").status_code == 429
        assert c.post("/monitor/run", json={"batch": []}).status_code == 429
        assert c.get("/monitor/runs/1/report").status_code == 404

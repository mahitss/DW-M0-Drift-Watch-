"""HTTP contract and transaction tests with isolated SQLite files."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import service
from backend.app import app
from src.anomaly.detector import fit_anomaly_detector
from src.monitoring.features import WEATHER


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "test.db").as_posix())
    with TestClient(app) as c:
        yield c


def test_registry_and_unknown_ids(client):
    h = client.get("/health").json()
    assert h["model_a"] == Path("artifacts/model_a.joblib").is_file()
    assert h["model_b"] == Path("artifacts/model_b.joblib").is_file()
    a, b = client.get("/models").json()
    assert not a["experimental"] and b["experimental"]
    assert client.get("/monitor/runs").json()["items"] == []
    assert client.get("/risk/latest").status_code == 404
    assert client.get("/drift/features/999").status_code == 404
    assert client.post("/alerts/999/resolve").status_code == 404


def observations(n):
    return [dict(dteday=str(t.date()), hr=t.hour, temp=.5, atemp=.4, hum=.8,
                 windspeed=.2, season=1, weathersit=2, workingday=1, prediction=50.)
            for t in pd.date_range("2013-01-01", periods=n, freq="h")]


@pytest.mark.parametrize("batch", [[], observations(3)])
def test_insufficient(client, batch):
    result = client.post("/monitor/run", json={"batch": batch})
    assert result.status_code == 200
    run = result.json()
    assert run["status"] == run["decision"]["level"] == "INSUFFICIENT_EVIDENCE"
    assert client.get("/risk/latest").json()["probability"] is None
    assert client.get(f"/drift/features/{run['id']}").status_code == 200
    assert client.get("/monitor/runs").json()["items"] == [run]
    alert = client.get("/alerts").json()["items"][0]
    path = f"/alerts/{alert['id']}/resolve"
    resolved = client.post(path).json()
    assert resolved["resolved_at"]
    assert client.post(path).json() == client.get("/alerts").json()["items"][0] == resolved


@pytest.mark.parametrize("payload", [{}, {"scenario": "unknown"}, {"scenario": "normal", "batch": []},
                                     {"batch": observations(1), "labeled_mode": True},
                                     {"batch": observations(1) * 2}, {"batch": observations(201)},
                                     {"scenario": "normal", "labeled_mode": "false"}])
def test_invalid(client, payload):
    response = client.post("/monitor/run", json=payload)
    assert response.status_code == 422 and "Traceback" not in response.text
    assert not client.get("/monitor/runs").json()["items"]


def test_stream_persistence(client):
    ref = pd.DataFrame(observations(200))
    ref["hum"] = np.linspace(.2, .5, len(ref))
    app.state.monitor.reference = (ref, ref.prediction, fit_anomaly_detector(ref[WEATHER]), None, None)
    batch = observations(400)
    first = client.post("/monitor/run", json={"batch": batch[:200]}).json()
    assert first["decision"]["level"] == "INFO"
    assert first["risk"]["status"] == "UNLABELED"
    assert client.post("/monitor/run", json={"batch": batch[:200]}).status_code == 422
    second = client.post("/monitor/run", json={"batch": batch[200:]}).json()
    assert second["decision"]["level"] == "WARNING"
    rows = client.get(f"/drift/features/{second['id']}").json()
    assert len(rows) == 7 and any(r["drift"] for r in rows)
    assert len(client.get("/monitor/runs").json()["items"]) == 2


def test_partial_stream_reference_reuse(client, tmp_path, monkeypatch):
    csv = tmp_path / "partial.csv"
    pd.DataFrame(observations(200)).to_csv(csv, index=False)
    monkeypatch.setattr(service, "CSV", csv)
    calls = []
    original = pd.read_csv

    def read(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", read)
    rows = observations(6)
    for start in (0, 3):
        response = client.post("/monitor/run", json={"batch": rows[start:start+3]})
        assert response.status_code == 200
        assert response.json()["end"] == f"2013-01-01T0{start+2}:00:00"
        assert response.json()["status"] == "INSUFFICIENT_EVIDENCE"
    assert calls == [csv]
    assert set(app.state.monitor.partial_reference) == set(WEATHER + service.CATEGORIES)
    assert client.post("/monitor/run", json={"batch": rows}).status_code == 422


def test_missing_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setattr(service, "ART", tmp_path)
    with TestClient(app) as c:
        assert c.get("/health").json()["status"] == "degraded"
        assert c.post("/monitor/run", json={"scenario": "normal"}).status_code == 503


def test_history_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "restart.db").as_posix())
    with TestClient(app) as first:
        run = first.post("/monitor/run", json={"batch": []}).json()
        key = first.get("/alerts").json()["items"][0]["id"]
        resolved = first.post(f"/alerts/{key}/resolve").json()
    with TestClient(app) as second:
        assert second.get("/monitor/runs").json()["items"] == [run]
        assert second.get("/alerts").json()["items"] == [resolved]


@pytest.mark.skipif(not all(Path(f).is_file() for f in (
    "artifacts/model_a.joblib", "artifacts/model_b.joblib", "data/raw/hour.csv")),
    reason="Run ingestion and both training commands for the real replay")
def test_real_labeled_replay(client, monkeypatch):
    from unittest.mock import Mock

    explain = Mock(wraps=service.explain_risk)
    monkeypatch.setattr(service, "explain_risk", explain)
    run = client.post("/monitor/run", json={"scenario": "concept", "window": 5,
                                            "labeled_mode": True}).json()
    risk = client.get("/risk/latest").json()
    assert risk["experimental"] and risk["run_id"] == run["id"]
    assert 0 <= risk["probability"] <= 1 and len(risk["attributions"]) == 14
    assert explain.call_count == 1
    assert run["metrics"]["rolling_mae"] is not None
    assert len(client.get(f"/drift/features/{run['id']}").json()) == 7
    plain = client.post("/monitor/run", json={"scenario": "normal"}).json()
    assert "rolling_mae" not in plain["metrics"]
    assert client.get("/risk/latest").json()["status"] == "UNLABELED"

"""Live projections, authorization and read-only Streamlit interactions."""
import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend import db
from backend.app import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "live.db").as_posix())
    for name in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY", "WEBHOOK_RETRY_WORKER"):
        monkeypatch.delenv("DRIFTWATCH_" + name, raising=False)
    with TestClient(app) as c:
        yield c


def record(source, window, level="INFO", psi=.2):
    payload = dict(source=source, window=window, rows=200, end=None, labeled_mode=False,
                   status="DRIFT", metrics={"max_psi": psi, "drifting_feature_share": .4},
                   risk=dict(status="UNLABELED", labeled_mode=False),
                   decision=dict(level=level, reasons=["drift"], confirmed=[], risk=None))
    with app.state.db.begin() as conn:
        return db.insert_run(conn, payload, {}, []).id


def test_live_per_source_budget_and_resolution(client):
    assert client.get("/monitor/live").json() == []
    first = record("stream:bikes:v2", 1, "WARNING", None)
    for i in range(4):
        record("batch:busy", i+1)
    response = client.get("/monitor/live?depth=2")
    assert response.headers["cache-control"] == "no-store"
    assert [p["run_id"] for p in response.json()] == [5, 4, first]
    params = {"source": ["stream:bikes:v2", "missing"]}
    point, = client.get("/monitor/live", params=params).json()
    assert point["max_psi"] is None and point["resolved_at"] is None
    assert "risk" not in point and "metrics" not in point
    alert = client.get("/alerts").json()["items"][-1]
    client.post(f"/alerts/{alert['id']}/resolve").raise_for_status()
    updated, = client.get("/monitor/live", params=params).json()
    assert updated["resolved_at"] and updated["level"] == "WARNING"
    assert client.get("/monitor/runs").json()["total"] == 5


def test_live_follows_latest_five_and_validates_limits(client):
    for i in range(6):
        record(f"batch:{i}", 1)
    assert [p["source"] for p in client.get("/monitor/live").json()] == [
        f"batch:{i}" for i in range(5, 0, -1)]
    for params in ({"depth": 0}, {"depth": 51}, {"source": ["a"]*6}, {"source": "a"*105}):
        assert client.get("/monitor/live", params=params).status_code == 422


def test_live_scopes(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "keys.db").as_posix())
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "read-test")
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "ingest-test")
    with TestClient(app) as c:
        assert c.get("/monitor/live").status_code == 401
        assert c.get("/monitor/live", headers={"X-API-Key": "ingest-test"}).status_code == 403
        assert c.get("/monitor/live", headers={"X-API-Key": "read-test"}).status_code == 200


def test_live_dashboard_read_only(client, monkeypatch):
    record("batch:a", 1)
    fixtures = {path: client.get(path).json() for path in
                ["/health", "/monitor/runs", "/monitor/streams", "/monitor/live"]}
    seen = []

    def send(self, request, **kwargs):
        assert request.method == "GET"
        seen.append(request.url)
        return httpx.Response(200, json=fixtures[request.url.path], request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    page = AppTest.from_file("../dashboard/app.py", default_timeout=90)
    page.session_state["workspace"] = "Live"
    page.run()
    assert not page.exception and page.metric[-1].value == "#1"
    assert page.metric[2].value == "1"
    page.multiselect(key="live_sources").set_value(["batch:a"]).run()
    assert seen[-1].params["source"] == "batch:a"
    fixtures["/monitor/live"][0]["resolved_at"] = "2027-01-01"
    page.toggle(key="live_enabled").set_value(False).run()
    assert page.metric[2].value == "0"
    assert page.dataframe[-1].value["State"].tolist() == ["Resolved"]
    assert not page.exception

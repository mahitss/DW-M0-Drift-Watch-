"""Named external-model streams use isolated SQLite and synthetic CSVs."""
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.app import app

PATH = "/monitor/streams"


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "streams.db").as_posix())
    for env in ("API_KEY", "INGEST_API_KEY", "READ_API_KEY", "ALERT_WEBHOOK_URL", "WEBHOOK_RETRY_WORKER"):
        monkeypatch.delenv("DRIFTWATCH_" + env, raising=False)


def sample(offset=0, *, labels=False, n=210, base=0):
    header = "x,prediction" + (",actual" if labels else "")
    return (header + "\n" + "".join(
        f"{base+i},{i+offset}" + (f",{i}" if labels else "") + "\n" for i in range(n))).encode()


def submit(client, dataset="rides", model="a", reference=None, batch=None, headers=None):
    return client.post(PATH, params=dict(dataset=dataset, model=model), headers=headers, files={
        "reference_file": ("ref.csv", reference or sample(), "text/csv"),
        "current_file": ("current.csv", batch or sample(500, labels=True), "text/csv")})


def test_independent_streams_survive_restart(isolated):
    with TestClient(app) as client:
        assert client.get(PATH).json()["total"] == 0
        first = submit(client).raise_for_status().json()
        assert first["window"] == 1 and first["decision"]["level"] == "INFO"
        assert first["metrics"]["prediction_drift"] == 1
        assert first["metrics"]["rolling_mae"] == first["metrics"]["rmse"] == 500
        assert first["risk"]["probability"] is None
        features = client.get(f"/drift/features/{first['id']}").json()
        assert {f["name"] for f in features} == {"x", "prediction"}
        other = submit(client, model="b", reference=sample(10), batch=sample(10, labels=True)).json()
        assert other["status"] == "NO_DRIFT" and other["window"] == 1
        assert submit(client, dataset="sales", reference=sample(500)).json()["status"] == "NO_DRIFT"
        assert submit(client, reference=sample(1)).status_code == 409
    with TestClient(app) as client:
        second = submit(client).raise_for_status().json()
        assert second["window"] == 2 and second["decision"]["level"] == "WARNING"
        assert "drift" in second["decision"]["confirmed"]
        page = client.get(PATH).json()
        assert page["total"] == 3
        a, b, c = page["items"]
        assert a["latest"] == second and b["latest"] == other
        assert a["reference_sha256"] != b["reference_sha256"]
        assert a["evaluation_sha256"] == b["evaluation_sha256"]
        assert client.get(PATH + "?limit=1&offset=2").json()["items"] == [c]
        history = client.get("/monitor/runs?dataset=rides&model=a").json()
        assert history["items"] == [second, first]
        assert client.get("/monitor/runs").json()["total"] == 4
        assert client.get("/monitor/runs?dataset=rides").status_code == 422


def test_schema_validation_and_unlabeled_batches(isolated):
    with TestClient(app) as client:
        for response in [submit(client, dataset="bad:id"), submit(client, reference=sample(n=20)),
                         submit(client, batch=b"x,prediction\n1,\n"),
                         submit(client, batch=b"x,prediction,actual\n1,1,bad\n"),
                         submit(client, batch=b"x,prediction,Actual\n1,1,0\n"),
                         submit(client, batch=b"z,prediction\n1,2\n")]:
            assert response.status_code == 422
        small = submit(client, batch=sample(n=10)).raise_for_status().json()
        assert small["status"] == "INSUFFICIENT_EVIDENCE"
        assert small["metrics"]["rolling_mae"] is None and small["metrics"]["prediction_psi"] is None
        assert client.get("/monitor/runs").json()["total"] == 1


def test_partial_labels_are_excluded_from_drift_and_errors_use_only_pairs(isolated):
    with TestClient(app) as client:
        response = submit(client, batch=b"prediction,x,actual\n3,1,1\n10,2,\n4,3,8\n")
        run = response.raise_for_status().json()
        assert run["metrics"]["label_count"] == 2
        assert run["metrics"]["rolling_mae"] == 3
        assert run["metrics"]["rmse"] == pytest.approx(10**.5)
        assert run["metrics"]["missing_count"] == 0
        assert run["metrics"]["shared_features"] == 2


def test_stream_auth(isolated, monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "submit-test")
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "read-test")
    read, ingest = {"X-API-Key": "read-test"}, {"X-API-Key": "submit-test"}
    with TestClient(app) as client:
        assert client.get(PATH).status_code == 401
        assert submit(client, headers=read).status_code == 403
        assert submit(client, headers=ingest).status_code == 200
        assert client.get(PATH, headers=ingest).status_code == 403
        assert client.get(PATH, headers=read).json()["total"] == 1


def test_concurrent_registration_pins_one_reference(isolated):
    with TestClient(app) as client, ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda n: submit(client, reference=sample(n)), [0, 1]))
        assert sorted(r.status_code for r in results) == [200, 409]


def test_dashboard_compares_selected_models(isolated, monkeypatch):
    with TestClient(app) as client:
        submit(client).raise_for_status()
        submit(client, model="b", batch=sample(20, labels=True, base=1)).raise_for_status()
        paths = ["/health", "/monitor/runs", PATH] + [
            f"/monitor/runs?dataset=rides&model={m}&limit=50" for m in ("a", "b")]
        fixtures = {p: client.get(p).raise_for_status().json() for p in paths}

    def send(self, request, **kwargs):
        return httpx.Response(200, json=fixtures[request.url.raw_path.decode()], request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    page = AppTest.from_file("../dashboard/app.py", default_timeout=90)
    page.session_state["workspace"] = "Streams"
    page.run()
    assert not page.exception
    assert page.dataframe[0].value["Stream"].tolist() == ["rides / a", "rides / b"]
    assert any("Do not rank" in w.value for w in page.warning)
    page.radio[0].set_value("MAE").run()
    assert not page.exception and len(page.get("plotly_chart")) == 1

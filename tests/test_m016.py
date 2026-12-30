"""Retry lifecycle, scrape permissions and deployment contracts."""
import json
import shutil
import subprocess
from configparser import ConfigParser
from pathlib import Path
from threading import Event

import pytest
import yaml
from fastapi.testclient import TestClient

from backend import db, webhooks
from backend.app import app
from src.data.ingest import URL


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "worker.db").as_posix())
    for suffix in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY", "WEBHOOK_RETRY_WORKER",
                   "WEBHOOK_RETRY_INTERVAL_SECONDS", "ALERT_WEBHOOK_URL", "WEBHOOK_SECRET"):
        monkeypatch.delenv("DRIFTWATCH_" + suffix, raising=False)


def test_retry_lifespan(monkeypatch, caplog):
    monkeypatch.setenv("DRIFTWATCH_ALERT_WEBHOOK_URL", "https://receiver.invalid/private-path")
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_SECRET", "private-signature")
    calls = []
    sent = Event()

    async def send(self, run):
        calls.append(run.id)
        if len(calls) == 1:
            return 503
        sent.set()
        return 200

    monkeypatch.setattr(webhooks.Dispatcher, "_send", send)
    with TestClient(app) as client:
        assert app.state.hooks.worker is None
        data = b"x,y\n" + b"1,\n,1\n" * 205
        files = {name: ("input.csv", data, "text/csv") for name in ("reference_file", "current_file")}
        run = client.post("/monitor/compare", files=files).raise_for_status().json()

    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_WORKER", "false")
    with TestClient(app) as client:
        assert app.state.hooks.worker is None
        assert client.get("/webhooks/deliveries").json()["items"][0]["status"] == "PENDING"
        with app.state.db.begin() as conn:
            conn.execute(db.deliveries.update().values(next_retry_at=db.now()))

    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_WORKER", "true")
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS", "5")
    original_due = db.due
    polls = []

    def transient_failure(engine):
        polls.append(True)
        if len(polls) == 1:
            raise RuntimeError("private-path")
        return original_due(engine)

    monkeypatch.setattr(db, "due", transient_failure)
    with TestClient(app):
        hooks = app.state.hooks
        assert hooks.worker is not None and not hooks.worker.done()
        assert sent.wait(20)
    assert len(polls) >= 2 and "retry_poll_failed" in caplog.text
    assert hooks.worker.done() and not hooks.worker.cancelled() and not hooks.pending
    assert calls == [run["id"], run["id"]]
    summaries = [json.loads(r.message) for r in caplog.records if r.name == "driftwatch.webhooks"
                 and "webhook_retry" in r.message]
    assert summaries[0] == dict(event="webhook_retry", processed=1, delivered=1, pending=0, exhausted=0)
    assert "private-path" not in caplog.text and "private-signature" not in caplog.text
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_WORKER", "false")
    with TestClient(app) as client:
        row = client.get("/webhooks/deliveries").json()["items"][0]
        assert row["status"] == "DELIVERED" and row["attempts"] == 2


def test_interval_floor(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_WORKER", "true")
    monkeypatch.setenv("DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS", "4")
    with pytest.raises(ValueError, match="at least 5"):
        with TestClient(app):
            pytest.fail("invalid retry interval admitted")


def test_metrics_access(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "test-reader")
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "test-writer")
    with TestClient(app) as client:
        assert client.get("/metrics", headers={"X-API-Key": "test-writer"}).status_code == 403
        result = client.get("/metrics", headers={"X-API-Key": "test-reader"})
        assert result.status_code == 200
        panels = json.loads(Path("ops/grafana/dashboards/driftwatch.json").read_text())["panels"]
        queries = [p["targets"][0]["expr"] for p in panels]
        names = [line.split()[0] for line in result.text.splitlines() if line.startswith("driftwatch_")]
        assert len(names) == 5 and all(any(name in q for q in queries) for name in names)


def test_scrape_contract():
    job = yaml.safe_load(Path("ops/prometheus/prometheus.yml").read_text())["scrape_configs"][0]
    assert job["static_configs"][0]["targets"] == ["api:8000"]
    assert job["metrics_path"] == "/metrics" and job["follow_redirects"] is False
    assert job["http_headers"] == {"X-API-Key": {"files": ["/run/secrets/metrics_key"]}}


def test_grafana_first_visit_configuration():
    grafana = yaml.safe_load(Path("docker-compose.yml").read_text())["services"]["grafana"]
    files = {}
    for mount in grafana["volumes"]:
        source, target, *flags = mount.split(":")
        if flags == ["ro"]:
            files[target] = Path(source)
    config = ConfigParser()
    config.read_string(files["/etc/grafana/grafana.ini"].read_text())
    overrides = files[config["unified_storage"]["overrides_path"]]
    assert yaml.safe_load(overrides.read_text()) == {"overrides": {}}
    cmd, shell, script, mode = grafana["healthcheck"]["test"]
    assert (cmd, shell, mode) == ("CMD", "sh", "--health")
    assert b"\r" not in files[script].read_bytes()


@pytest.mark.skipif(not shutil.which("docker"), reason="Docker CLI unavailable")
def test_observability_profile():
    subprocess.run(["docker", "compose", "--profile", "observability", "config", "--quiet"],
                   check=True, timeout=120)


def test_fixed_ingest_source():
    # Bandit B310 review guard for the frozen ingestion module.
    assert URL == "https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip"

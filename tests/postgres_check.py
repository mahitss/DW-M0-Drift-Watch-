"""Opt-in live test: pytest -v tests/postgres_check.py. Owns one random Compose project."""

import secrets
import socket
import subprocess
import time
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from backend.app import app


def test_postgres_restart(monkeypatch):
    project = "dwcheck-" + uuid4().hex
    secret = secrets.token_hex(32)
    monkeypatch.setenv("POSTGRES_PASSWORD", secret)
    # An automatically published Docker port can change on restart.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setenv("DRIFTWATCH_PG_PORT", str(port))
    monkeypatch.delenv("DRIFTWATCH_API_KEY", raising=False)
    monkeypatch.delenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", raising=False)
    for name in ("DRIFTWATCH_ALERT_WEBHOOK_URL", "DRIFTWATCH_WEBHOOK_SECRET",
                 "DRIFTWATCH_ALLOW_INSECURE_WEBHOOK"):
        monkeypatch.delenv(name, raising=False)

    def compose(*args):
        return subprocess.check_output(
            ["docker", "compose", "-p", project, "--profile", "postgres", *args],
            text=True, timeout=300).strip()

    try:
        compose("up", "-d", "--wait", "postgres")
        assert compose("port", "postgres", "5432") == f"127.0.0.1:{port}"
        monkeypatch.setenv("DATABASE_URL",
                           f"postgresql+psycopg://driftwatch:{secret}@127.0.0.1:{port}/driftwatch")
        with TestClient(app) as client:
            assert client.get("/health").json()["webhook_enabled"] is False
            with app.state.db.connect() as conn:
                assert conn.dialect.name == "postgresql"
                assert conn.dialect.server_version_info[0] == 16
            assert client.get("/ready").json()["database"]
            assert len(client.get("/models").json()) == 2
            result = client.post("/monitor/run", json={"scenario": "concept", "window": 5,
                                                       "labeled_mode": True})
            assert result.status_code == 200
            run = result.json()
            assert run["risk"]["status"] == "AVAILABLE"
            alert = client.get("/alerts").json()["items"][0]
            resolved = client.post(f"/alerts/{alert['id']}/resolve").json()
            assert resolved["resolved_at"]
            compose("restart", "postgres")
            compose("up", "-d", "--wait", "postgres")
            assert compose("port", "postgres", "5432") == f"127.0.0.1:{port}"
            deadline = time.monotonic() + 60
            while client.get("/ready").status_code != 200:
                assert time.monotonic() < deadline, "API did not reconnect"
                time.sleep(1)
            assert client.get("/monitor/runs").json()["items"] == [run]
        with TestClient(app) as client:
            assert client.get("/monitor/runs?limit=1").json()["items"] == [run]
            assert client.get("/alerts").json()["items"] == [resolved]
            assert len(client.get(f"/drift/features/{run['id']}").json()) == 7
            assert client.get("/risk/latest").json()["probability"] == run["risk"]["probability"]

        # The container uses service DNS, while the host test above uses the published port.
        monkeypatch.setenv("DATABASE_URL",
                           f"postgresql+psycopg://driftwatch:{secret}@postgres:5432/driftwatch")
        key = secrets.token_hex(32)
        monkeypatch.setenv("DRIFTWATCH_API_KEY", key)
        monkeypatch.setenv("DRIFTWATCH_ALERT_WEBHOOK_URL", "https://receiver.invalid/notify")
        compose("up", "-d", "--wait", "--no-build")
        assert compose("exec", "-T", "api", "python", "-c",
                       "from importlib.metadata import version; print(version('driftwatch'))") == "1.8.0rc1"
        with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=60) as api:
            assert api.get("http://127.0.0.1:8501/").status_code == 200
            assert api.get("/openapi.json").json()["info"]["version"] == "1.8.0-rc1"
            health = api.get("/health")
            assert health.json()["webhook_enabled"] is True
            assert "receiver.invalid" not in health.text
            assert api.get("/monitor/runs").status_code == 401
            api.headers["X-API-Key"] = key
            assert api.get("/ready").status_code == 200
            assert api.get("/monitor/runs").json()["items"] == [run]

            def csv_part(offset):
                values = "latency\n" + "".join(f"{i + offset}\n" for i in range(205))
                return "sample.csv", values.encode(), "text/csv"

            response = api.post("/monitor/compare", files={
                "reference_file": csv_part(0), "current_file": csv_part(500)})
            response.raise_for_status()
            pair = response.json()
            assert pair["status"] == "DRIFT" and pair["source_type"] == "custom_pair"
            assert pair["model_b_status"] == "UNAVAILABLE_CUSTOM_PAIR"
            report_url = f"/monitor/runs/{pair['id']}/report?format=json"
            report = api.get(report_url).json()
            assert report["features"][0]["name"] == "latency"

            def check_pages():
                for offset, items in enumerate(([pair], [run], [])):
                    page = api.get("/monitor/runs", params={"limit": 1, "offset": offset}).json()
                    assert page == dict(total=2, limit=1, offset=offset, items=items)

            check_pages()
            compose("restart", "postgres")
            compose("up", "-d", "--wait", "postgres")
            compose("restart", "api")
            compose("up", "-d", "--wait", "--no-build")
            assert api.get("/ready").status_code == 200
            check_pages()
            assert api.get(report_url).json() == report
            assert api.get("/alerts").json()["items"][1] == resolved
    finally:
        compose("down", "--volumes")
        assert not compose("ps", "-aq")
        assert not subprocess.check_output(
            ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"],
            text=True, timeout=30).strip()

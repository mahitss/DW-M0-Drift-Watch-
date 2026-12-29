"""Opt-in live test: pytest -v tests/postgres_check.py. Owns one random Compose project."""

import secrets
import socket
import subprocess
import time
from uuid import uuid4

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
    finally:
        compose("down", "--volumes")

"""Opt in with DRIFTWATCH_PG_TEST_URL pointing to a PostgreSQL 16 test DB."""

import os
import secrets
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError


@pytest.fixture
def pg_url():
    raw = os.getenv("DRIFTWATCH_PG_TEST_URL")
    if not raw:
        pytest.skip("Set DRIFTWATCH_PG_TEST_URL to enable PostgreSQL concurrency")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        pytest.fail("Expected PostgreSQL test URL")
    url = url.set(drivername="postgresql+psycopg")
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    schema = "dw_test_" + uuid4().hex
    try:
        try:
            conn = engine.connect()
        except OperationalError:
            pytest.skip("PostgreSQL test connection unavailable")
        with conn:
            if conn.dialect.server_version_info[0] != 16:
                pytest.skip("Requires PostgreSQL 16")
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            conn.commit()
            try:
                scoped = url.update_query_dict({"options": f"-csearch_path={schema}"})
                yield scoped.render_as_string(hide_password=False)
            finally:
                conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
                conn.commit()
    finally:
        engine.dispose()


@contextmanager
def worker(url):
    key = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith("DRIFTWATCH_")}
    env.update(DATABASE_URL=url, DRIFTWATCH_API_KEY=key, OMP_NUM_THREADS="1")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1",
         "--port", str(port), "--no-access-log"], env=env)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                          headers={"X-API-Key": key}, timeout=90) as client:
            deadline = time.monotonic() + 240
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    if client.get("/ready", timeout=3).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.2)
            else:
                pytest.fail("Worker failed to become ready")
            yield client
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_pg_concurrency(pg_url):
    # Stagger startup to isolate request contention from schema initialization.
    with ExitStack() as stack:
        clients = [stack.enter_context(worker(pg_url)) for _ in range(2)]
        barrier = Barrier(6, timeout=30)

        def csv(start):
            data = "latency\n" + "".join(f"{start+i}\n" for i in range(205))
            return "sample.csv", data.encode(), "text/csv"

        def request(i):
            client = clients[(i // 3) % 2]
            barrier.wait()
            if i % 3 == 0:
                return client.post("/monitor/run", json={"batch": [], "stream": "shared"})
            if i % 3 == 1:
                return client.post("/monitor/compare", files={
                    "reference_file": csv(0), "current_file": csv(500)})
            return client.get("/monitor/runs", params={"limit": 20})

        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(request, range(18)))
        assert [r.status_code for r in responses] == [200] * 18
        writes = [r.json() for i, r in enumerate(responses) if i % 3 != 2]
        ids = sorted((run["id"] for run in writes), reverse=True)
        assert len(set(ids)) == 12
        assert all(r.json()["status"] == "DRIFT" for r in responses[1::3])
        # In-flight sequences can commit out of order. Check each snapshot
        # against its own total and only demand final order after all commits.
        for response in responses[2::3]:
            page = response.json()
            seen = [run["id"] for run in page["items"]]
            assert len(seen) == page["total"]
            assert seen == sorted(set(seen), reverse=True)
            assert set(seen) <= set(ids)
        for client in clients:
            for offset in range(0, 16, 3):
                page = client.get("/monitor/runs", params={
                    "limit": 3, "offset": offset}).raise_for_status().json()
                assert page["total"] == 12
                assert [r["id"] for r in page["items"]] == ids[offset:offset+3]
            alerts = client.get("/alerts").raise_for_status().json()
            assert alerts["total"] == 12
            assert len({a["id"] for a in alerts["items"]}) == 12
            assert sorted((a["run_id"] for a in alerts["items"]), reverse=True) == ids

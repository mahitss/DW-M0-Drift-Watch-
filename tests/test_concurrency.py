"""Concurrent API smoke checks against a file-backed SQLite database."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from backend.app import app


@pytest.mark.parametrize("limit,accepted", [(20, 12), (5, 5)])
def test_concurrent_runs_and_pages(tmp_path, monkeypatch, limit, accepted):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "load.db").as_posix())
    monkeypatch.setenv("DRIFTWATCH_RATE_LIMIT_PER_MIN", str(limit))
    monkeypatch.delenv("DRIFTWATCH_API_KEY", raising=False)
    barrier = Barrier(8, timeout=30)
    with TestClient(app) as client:
        def hit(i):
            barrier.wait()
            if i % 2:
                return client.post("/monitor/run", json={"batch": [], "stream": "same"})
            return client.get("/monitor/runs", params={"limit": 3, "offset": i % 5})

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(hit, range(24)))
        writes = responses[1::2]
        ids = sorted(r.json()["id"] for r in writes if r.status_code == 200)
        assert ids == list(range(1, accepted + 1))
        rejected = [r for r in writes if r.status_code == 429]
        assert len(rejected) == 12 - accepted
        assert all(int(r.headers["Retry-After"]) > 0 for r in rejected)
        for r in responses[::2]:
            assert r.status_code == 200
            page = r.json()
            assert 0 <= page["total"] <= accepted
            expected = list(range(page["total"], 0, -1))
            offset = int(r.request.url.params["offset"])
            assert [item["id"] for item in page["items"]] == expected[offset:offset+3]
        runs = client.get("/monitor/runs").json()
        alerts = client.get("/alerts").json()
        assert runs["total"] == alerts["total"] == accepted
        assert [a["run_id"] for a in alerts["items"]] == ids[::-1]

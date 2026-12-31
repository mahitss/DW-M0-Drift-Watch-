import asyncio
import json

import httpx
import pytest

from scripts.benchmark_queue import drive, schedule


def test_schedule_is_absolute_and_balanced():
    plan = schedule(0.5, 16)
    assert [t for t, _, _ in plan] == list(range(0, 16, 2))
    assert [(t, i) for t, path, i in plan if path == "/monitor/run"] == [(6, 0), (14, 1)]


@pytest.mark.parametrize("rate,seconds", [(0, 10), (-2, -2), (1, 5), (0.9, 9), (10, 401)])
def test_schedule_limits(rate, seconds):
    with pytest.raises(ValueError):
        schedule(rate, seconds)


def test_driver_counts_pool_timeouts_and_overlaps(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "read")
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "write")
    client = httpx.AsyncClient

    async def run():
        posted = asyncio.Event()

        async def respond(request):
            if request.url.path == "/health" and not request.extensions.get("trace"):
                return httpx.Response(200)
            if request.method == "POST":
                assert request.headers["X-API-Key"] == "write"
                assert json.loads(request.content)["stream"] == "live0_epoch0"
                posted.set()
                return httpx.Response(200, json={"risk": {"status": "AVAILABLE"}})
            if request.url.path == "/metrics":
                assert request.headers["X-API-Key"] == "read"
                raise httpx.PoolTimeout("simulated")
            await asyncio.wait_for(posted.wait(), 2)
            return httpx.Response(200)

        monkeypatch.setattr(httpx, "AsyncClient",
                            lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
        return await drive(1234, 4, 1, [[{"batch": []}]])

    report = asyncio.run(run())
    assert report["peak"] >= 2
    assert report["routes"]["/metrics"]["statuses"] == {"PoolTimeout": 1}
    assert not report["routes"]["/metrics"]["pass"]
    assert report["routes"]["/monitor/run"]["statuses"] == {"200": 1}

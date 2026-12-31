import asyncio
import json

import httpx
import pytest

from scripts.benchmark_live import arrivals, live_payload
from scripts.offhost_dr import digest, restore


def test_live_order_and_rollover():
    streams = [[{"batch": [i, j], "labeled_mode": True} for j in range(20)]
               for i in range(4)]
    posts = [live_payload(streams, i) for i in range(120)]
    assert len({p["stream"] for p in posts}) == 8
    for i in range(4):
        assert [p["batch"] for p in posts[i::4]] == [[i, j % 20] for j in range(30)]
        assert posts[i]["stream"] != posts[i + 80]["stream"]
    assert "stream" not in streams[0][0]


def test_live_arrivals_use_ingest_and_no_scenario(capsys):
    writes = []

    async def handle(request):
        if request.method == "POST":
            assert request.headers["X-API-Key"] == "ingest"
            writes.append(json.loads(request.content))
        return httpx.Response(200, json={"risk": {"status": "AVAILABLE"}})

    async def trial():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle),
                                     base_url="http://test") as client:
            await arrivals(client, 8, 1, {}, {"X-API-Key": "ingest"}, {"scenario": "normal"},
                           [[{"batch": [1]}, {"batch": [2]}]])

    asyncio.run(trial())
    assert writes == [{"batch": [i], "stream": "live0_epoch0"} for i in (1, 2)]
    assert json.loads(capsys.readouterr().out)["workload"] == "live"


def test_recovery_rejects_corrupt_download_before_copy(tmp_path, monkeypatch):
    archive = tmp_path / "synthetic.dump"
    archive.write_bytes(b"tampered")
    monkeypatch.setenv("ARCHIVE_SHA", "0" * 64)
    with pytest.raises(RuntimeError, match="Downloaded archive mismatch"):
        restore(None, None, None, archive)


def test_recovery_fingerprint_covers_sequence_and_queue():
    state = {"sequences": {"alerts": (2, True)}, "queue": [("PENDING", 503)]}
    assert digest(state) == digest(json.loads(json.dumps(state)))
    assert digest(state) != digest(dict(state, sequences={"alerts": (1, True)}))
    assert digest(state) != digest(dict(state, queue=[]))

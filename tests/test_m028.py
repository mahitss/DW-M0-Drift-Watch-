import asyncio
import hashlib

import httpx
import pytest

from scripts.benchmark_live import arrivals, evaluate
from scripts.pg_backup_restore_check import rotate


def test_budgets_are_inclusive_and_unrounded():
    samples = [(10, "200")] * 95 + [(20, "200")] * 4 + [(30, "503")]
    assert evaluate(samples, 1, (10, 20, 1))["pass"]
    for limits in ((9.9999, 20, 1), (10, 19, 1), (10, 20, 0)):
        assert not evaluate(samples, 1, limits)["pass"]


def test_open_loop_overlaps_and_accounts_for_failures(capsys):
    async def trial():
        started = asyncio.Event()
        paths = []

        async def handle(request):
            paths.append(request.url.path)
            if len(paths) == 4:
                started.set()
            await asyncio.wait_for(started.wait(), 2)
            if request.method == "POST":
                raise httpx.ReadTimeout("test")
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle),
                                     base_url="http://test") as client:
            assert not await arrivals(client, 4, 1, {}, {}, {})
        assert set(paths) == {"/health", "/metrics", "/monitor/runs", "/monitor/run"}

    asyncio.run(trial())
    assert '"ReadTimeout": 1' in capsys.readouterr().out


def test_rotation_preserves_newest(tmp_path):
    digest = hashlib.sha256(b"archive").hexdigest()
    copies = rotate(tmp_path, 2, lambda p: p.write_bytes(b"archive"), digest)
    assert [p.stem for p in copies] == ["generation-1", "generation-2"]
    assert set(tmp_path.iterdir()) == set(copies)


def test_corrupt_copy_does_not_evict_good_backup(tmp_path):
    copies = iter([b"good", b"bad"])
    with pytest.raises(RuntimeError, match="checksum"):
        rotate(tmp_path, 1, lambda p: p.write_bytes(next(copies)), hashlib.sha256(b"good").hexdigest())
    assert (tmp_path / "generation-0.dump").read_bytes() == b"good"

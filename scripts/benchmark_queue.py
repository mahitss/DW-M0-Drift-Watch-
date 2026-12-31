"""Paired open-loop trials. Run from the repo root with python -m scripts.benchmark_queue."""
import argparse
import asyncio
from collections import defaultdict
from contextlib import contextmanager
import json
import os
from secrets import token_hex
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

import httpx

from scripts.benchmark_health import percentiles
from scripts.benchmark_live import SLOS, batches, evaluate, live_payload, verify_live
from scripts.pg_backup_restore_check import api, postgres


@contextmanager
def timings(samples):
    import backend.app as server

    writer = server.writer
    monitor = server.app.state.monitor
    pool = server.app.state.db.pool

    class TimedLock:
        def __enter__(self):
            start = perf_counter()
            writer.acquire()
            self.entered = perf_counter()
            samples["lock_wait"].append((self.entered - start) * 1000)

        def __exit__(self, *args):
            try:
                samples["lock_held"].append((perf_counter() - self.entered) * 1000)
            finally:
                writer.release()

    def timed(fn, key):
        def invoke(*args, **kwargs):
            start = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                samples[key].append((perf_counter() - start) * 1000)
        return invoke

    with patch.object(server, "writer", TimedLock()), \
            patch.object(pool, "connect", timed(pool.connect, "checkout")), \
            patch.object(monitor, "evaluate", timed(monitor.evaluate, "evaluation")):
        yield


def schedule(rate, seconds):
    if rate <= 0 or seconds <= 0:
        raise ValueError("Rate and duration must be positive")
    count = round(rate * seconds)
    if not 4 <= count <= 4000 or count % 4 or abs(count - rate * seconds) > 1e-8:
        raise ValueError("Use 4-4000 arrivals in complete four-route cycles")
    return [(i / rate, path, i // 4) for i, path in
            enumerate(list(SLOS) * (count // 4))]


async def drive(port, rate, seconds, streams):
    plan = schedule(rate, seconds)
    bodies = [json.dumps(live_payload(streams, i), allow_nan=False).encode()
              for i in range(len(plan) // 4)]
    read = {"X-API-Key": os.environ["DRIFTWATCH_READ_API_KEY"]}
    ingest = {"X-API-Key": os.environ["DRIFTWATCH_INGEST_API_KEY"],
              "Content-Type": "application/json"}
    rows = defaultdict(list)
    active = peak = 0
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",
                                 trust_env=False, timeout=90) as client:
        (await client.get("/health")).raise_for_status()

        async def send(offset, path, cycle):
            nonlocal active, peak
            due = start + offset
            await asyncio.sleep(max(0, due - perf_counter()))
            dispatch = perf_counter()
            active += 1
            peak = max(peak, active)
            wire = None

            async def trace(event, info):
                nonlocal wire
                if event == "http11.send_request_headers.started":
                    wire = perf_counter()

            post = path == "/monitor/run"
            try:
                response = await client.request(
                    "POST" if post else "GET", path, extensions={"trace": trace},
                    headers=ingest if post else ({} if path == "/health" else read),
                    content=bodies[cycle] if post else None)
                code = str(response.status_code)
                if post and code == "200" and response.json()["risk"]["status"] != "AVAILABLE":
                    code = "risk_unavailable"
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                code = type(exc).__name__
            active -= 1
            rows[path].append((offset, (perf_counter() - due) * 1000, code,
                               (dispatch - due) * 1000,
                               None if wire is None else (wire - dispatch) * 1000))

        start = perf_counter()
        await asyncio.gather(*(send(*entry) for entry in plan))
        elapsed = max(seconds, perf_counter() - start)
    routes = {}
    for path, values in rows.items():
        stats = evaluate([(v[1], v[2]) for v in values], elapsed, SLOS[path])
        wire = [v[4] for v in values if v[4] is not None]
        stats["pre_send_p95"] = percentiles(wire)[1] if wire else None
        stats["lag_p95"] = percentiles([v[3] for v in values])[1]
        ordered = sorted(values)
        n = max(1, len(values) // 2)
        stats["half_p95"] = [percentiles([v[1] for v in group])[1]
                             for group in (ordered[:n], ordered[n:] or ordered)]
        routes[path] = stats
    return dict(pid=os.getpid(), peak=peak, drain_ms=round((elapsed-seconds)*1000, 3),
                completed_rps=round(len(plan)/elapsed, 3), routes=routes)


def trial(mode, rate, seconds):
    plan = schedule(rate, seconds)
    for name in list(os.environ):
        if name.startswith("DRIFTWATCH_"):
            del os.environ[name]
    for key in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY"):
        os.environ["DRIFTWATCH_" + key] = token_hex(24)
    os.environ.update(OMP_NUM_THREADS="1", DRIFTWATCH_RATE_LIMIT_PER_MIN="600")
    samples = defaultdict(list)
    with postgres() as (_, _, url):
        os.environ["DATABASE_URL"] = url
        with api() as (client, port):
            streams = batches()
            for i in range(4):
                body = dict(live_payload(streams, i), stream=f"warm{i}")
                client.post("/monitor/run", json=body).raise_for_status()
            with timings(samples):
                if mode == "shared":
                    result = asyncio.run(drive(port, rate, seconds, streams))
                else:
                    env = {k: v for k, v in os.environ.items()
                           if k not in {"DATABASE_URL", "POSTGRES_PASSWORD", "DRIFTWATCH_API_KEY"}}
                    raw = subprocess.check_output(
                        [sys.executable, "-m", "scripts.benchmark_queue", "driver"],
                        env=env, input=json.dumps([port, rate, seconds, streams]).encode())
                    result = json.loads(raw)
        result.update(mode=mode, server_pid=os.getpid(), rate=rate, seconds=seconds,
                      stages={k: percentiles(v) for k, v in samples.items() if v})
        result["utilization"] = round(sum(samples["lock_held"]) / (seconds * 1000), 4)
        print("RESULT", json.dumps(result), flush=True)
        verify_live(url, len(plan) // 4)
        return all(row["pass"] for row in result["routes"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["shared", "isolated", "driver"])
    parser.add_argument("--rps", type=float, default=4)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    if args.mode == "driver":
        print(json.dumps(asyncio.run(drive(*json.load(sys.stdin)))))
    elif not trial(args.mode, args.rps, args.seconds):
        sys.exit(1)

"""Fixed arrivals on local disposable PostgreSQL. Times are nearest-rank ms."""
import argparse
import asyncio
from collections import defaultdict
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
from secrets import token_hex
import sys
from threading import local
from time import perf_counter
from unittest.mock import patch

import anyio
import httpx

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--short-switch", action="store_true",
                        help="Use a 1 ms CPython switch interval only in this test process")
    if parser.parse_args().short_switch:
        sys.setswitchinterval(.001)
    print("switch interval ms", sys.getswitchinterval() * 1000, flush=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.benchmark_live import Spans, batches
from scripts.load_test import summarize
from scripts.pg_backup_restore_check import api, postgres


@contextmanager
def instrument(samples):
    """Scope timing wrappers to this single benchmark process."""
    from backend.app import app, service

    pool = app.state.db.pool
    connect = pool.connect
    health = service.health
    dispatch = anyio.to_thread.run_sync
    worker = local()

    async def timed_dispatch(fn, *args, **kwargs):
        limiter = anyio.to_thread.current_default_thread_limiter()
        samples["tokens"].append(limiter.borrowed_tokens)
        samples["capacity"].append(limiter.total_tokens)

        def invoke(*values):
            worker.delay = (perf_counter() - start) * 1000
            worker.checkouts = 0
            worker.health = False
            try:
                return fn(*values)
            finally:
                if worker.health:
                    samples["health_checkouts"].append(worker.checkouts)

        start = perf_counter()
        return await dispatch(invoke, *args, **kwargs)

    def timed_health(*args, **kwargs):
        worker.health = True
        samples["dispatch"].append(worker.delay)
        start = perf_counter()
        result = health(*args, **kwargs)
        samples["file_checks"].append((perf_counter() - start) * 1000)
        return result

    def checkout():
        worker.checkouts = getattr(worker, "checkouts", 0) + 1
        samples["checked_out"].append(pool.checkedout())
        start = perf_counter()
        result = connect()
        samples["checkout"].append((perf_counter() - start) * 1000)
        return result

    with patch.object(anyio.to_thread, "run_sync", timed_dispatch), \
            patch.object(service, "health", timed_health), patch.object(pool, "connect", checkout):
        yield


def percentiles(values):
    stats = summarize([(v, "200") for v in values], 1)
    return [stats[key] for key in ("p50_ms", "p95_ms", "p99_ms")]


async def trial(port, payloads):
    spans = Spans()
    logging.getLogger("driftwatch.http").addHandler(spans)
    samples = defaultdict(list)
    key = {"X-API-Key": os.environ["DRIFTWATCH_INGEST_API_KEY"],
           "Content-Type": "application/json"}
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=90) as reads, \
            httpx.AsyncClient(base_url=base, trust_env=False, timeout=90) as writes:

        async def send(due, body=None):
            await asyncio.sleep(max(0, due - perf_counter()))
            start = perf_counter()
            if body is None:
                response = await reads.get("/health")
            else:
                response = await writes.post("/monitor/run", headers=key, content=body)
            end = perf_counter()
            if response.status_code != 200:
                raise RuntimeError(f"Unexpected HTTP {response.status_code}")
            if body is None:
                samples["schedule_lag"].append((start - due) * 1000)
                samples["client"].append((end - start) * 1000)
                samples["scheduled"].append((end - due) * 1000)
                samples["middleware"].append(spans.ms[response.headers["X-Request-ID"]])
            else:
                if response.json()["risk"]["status"] != "AVAILABLE":
                    raise RuntimeError("Expected labeled live risk")
                samples["write"].append((end - start) * 1000)
                samples["write_lag"].append((start - due) * 1000)

        # Prime models, connections and workers before the measured phases.
        await send(perf_counter(), json.dumps(dict(scenario="normal", labeled_mode=True)))
        await send(perf_counter())
        bodies = iter(json.dumps(batch) for cycle in zip(*payloads) for batch in cycle)
        with instrument(samples):
            for phase in ("idle1", "mixed1", "mixed2", "idle2"):
                mixed = phase.startswith("mixed")
                data = [next(bodies) for _ in range(40)] if mixed else []
                samples.clear()
                start = perf_counter() + .2
                # Independent absolute deadlines. No worker waits on a prior response.
                jobs = [send(start + i / 10) for i in range(200)]
                jobs.extend(send(start + i / 2 + .05, body) for i, body in enumerate(data))
                await asyncio.gather(*jobs)
                if len(samples["health_checkouts"]) != 200:
                    raise RuntimeError("Health instrumentation incomplete")
                result = dict(phase=phase, health_db=sum(samples["health_checkouts"]),
                              max_borrowed=max(samples["tokens"]),
                              capacity=min(samples["capacity"]),
                              max_checked_out=max(samples["checked_out"], default=0))
                for name in ("client", "scheduled", "schedule_lag", "middleware",
                             "dispatch", "file_checks", "write", "write_lag", "checkout"):
                    if samples[name]:
                        result[name] = percentiles(samples[name])
                print(json.dumps(result), flush=True)


if __name__ == "__main__":
    for name in list(os.environ):
        if name.startswith("DRIFTWATCH_"):
            del os.environ[name]
    os.environ.update(OMP_NUM_THREADS="1", DRIFTWATCH_RATE_LIMIT_PER_MIN="600",
                      DRIFTWATCH_API_KEY=token_hex(24), DRIFTWATCH_INGEST_API_KEY=token_hex(24))
    with postgres() as (_, _, url):
        os.environ["DATABASE_URL"] = url
        with api() as (_, port):
            asyncio.run(trial(port, batches()))

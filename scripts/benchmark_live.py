"""Fixed-work PostgreSQL comparison. One process per trial, from the repo root.

Each route reports client p50/p95/p99 then middleware p95 in milliseconds.
"""
import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
from secrets import token_hex
import sys
from time import perf_counter

import httpx
import psycopg

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.load_test import summarize
from scripts.pg_backup_restore_check import api, postgres


class Spans(logging.Handler):
    def __init__(self):
        super().__init__()
        self.ms = {}

    def emit(self, record):
        event = json.loads(record.getMessage())
        self.ms[event["request_id"]] = event["latency_ms"]


def batches():
    import pandas as pd
    from backend.app import app
    from backend.service import CSV, WEATHER, CATEGORIES, build_features

    frame = pd.read_csv(CSV)
    frame["prediction"] = app.state.monitor.reference[3].predict(build_features(frame))
    records = frame[["dteday", "hr", *WEATHER, *CATEGORIES, "cnt", "prediction"]]
    return [[dict(stream=f"live{i}", labeled_mode=True,
                  batch=records.iloc[j:j+200].to_dict("records"))
             for j in range(i*4000, (i+1)*4000, 200)] for i in range(4)]


async def run(port, spans, payloads, probe=False):
    routes = ["/health", "/metrics", "/monitor/runs?limit=10"]
    replay = dict(scenario="normal", labeled_mode=True)
    read = {"X-API-Key": os.environ["DRIFTWATCH_READ_API_KEY"]}
    ingest = {"X-API-Key": os.environ["DRIFTWATCH_INGEST_API_KEY"]}
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",
                                 trust_env=False, timeout=90) as client:
        async def phase(name, cycles, writes, pause=0):
            samples = {path: [] for path in routes}
            if writes:
                samples["/monitor/run"] = []

            async def worker(i):
                for j in range(cycles):
                    for path in samples:
                        if pause:
                            await asyncio.sleep(pause)
                        post = path == "/monitor/run"
                        kwargs = dict(headers=ingest, json=writes[i][j]) if post else (
                            {} if path == "/health" else dict(headers=read))
                        start = perf_counter()
                        response = await client.request("POST" if post else "GET", path, **kwargs)
                        ms = (perf_counter() - start) * 1000
                        if response.status_code != 200:
                            raise RuntimeError(f"{path} returned {response.status_code}")
                        if post and response.json()["risk"]["status"] != "AVAILABLE":
                            raise RuntimeError("Missing labeled risk")
                        server = spans.ms[response.headers["X-Request-ID"]]
                        samples[path].append((ms, server))

            start = perf_counter()
            await asyncio.gather(*(worker(i) for i in range(4)))
            elapsed = perf_counter() - start
            report = {}
            for path, pairs in samples.items():
                client_ms, server_ms = zip(*pairs)
                stats = summarize([(x, "200") for x in client_ms], elapsed)
                report[path] = [stats["p50_ms"], stats["p95_ms"], stats["p99_ms"],
                                summarize([(x, "200") for x in server_ms], elapsed)["p95_ms"]]
            print(name, round(sum(map(len, samples.values())) / elapsed, 3),
                  json.dumps(report), flush=True)

        await phase("warmup", 1, [[replay]] * 4)
        if probe:
            # Hold database contents fixed. Pause outside each request timer.
            for pause in (0, .3, .3, 0):
                await phase(f"read-pause-{pause}", 15, None, pause)
            return
        await phase("reads", 40, None)
        await phase("replay", 40, [[replay] * 40] * 4)
        await phase("live", 20, payloads)


def verify(url):
    with psycopg.connect(url) as conn:
        rows = conn.execute("""
            SELECT r.source, r.payload::jsonb - 'created_at', r.state,
                   a.payload::jsonb - 'created_at', a.resolved_at, f.name, f.payload
            FROM monitoring_runs r JOIN alerts a ON a.run_id=r.id
            JOIN feature_drift_results f ON f.run_id=r.id
            WHERE r.source LIKE 'batch:live%' ORDER BY r.source, r.id, f.name
        """).fetchall()
        if len(rows) != 560 or conn.execute("SELECT count(*) FROM monitoring_runs").fetchone()[0] != 244:
            raise RuntimeError("Unexpected database totals")
        print("live digest", hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-probe", action="store_true",
                        help="Compare paced and unpaced reads on an unchanged database")
    args = parser.parse_args()
    for name in list(os.environ):
        if name.startswith("DRIFTWATCH_"):
            del os.environ[name]
    for key in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY"):
        os.environ["DRIFTWATCH_" + key] = token_hex(24)
    os.environ.update(OMP_NUM_THREADS="1", DRIFTWATCH_RATE_LIMIT_PER_MIN="600")
    with postgres() as (_, _, url):
        os.environ["DATABASE_URL"] = url
        with api() as (client, port):
            spans = Spans()
            logging.getLogger("driftwatch.http").addHandler(spans)
            asyncio.run(run(port, spans, None if args.read_probe else batches(), args.read_probe))
        if not args.read_probe:
            verify(url)

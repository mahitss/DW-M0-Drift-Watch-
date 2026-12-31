"""Fixed-work or open-loop PostgreSQL comparison. One process per trial.

Each route reports client p50/p95/p99 then middleware p95 in milliseconds.
"""
import argparse
import asyncio
import hashlib
import json
import logging
import math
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


# Local budgets: p95 ms, p99 ms, error percent.
SLOS = {
    "/health": (100, 250, 1),
    "/metrics": (250, 500, 1),
    "/monitor/runs?limit=10": (250, 500, 1),
    "/monitor/run": (1500, 3000, 1),
}


def evaluate(samples, elapsed, limits):
    stats = summarize(samples, elapsed)
    times = sorted(ms for ms, _ in samples)
    n = len(times)
    errors = n - stats["statuses"].get("200", 0)
    # Gate on unrounded nearest ranks, including unsuccessful requests.
    stats["pass"] = (times[math.ceil(.95*n)-1] <= limits[0]
                     and times[math.ceil(.99*n)-1] <= limits[1]
                     and 100 * errors <= limits[2] * n)
    return stats


def live_payload(streams, index):
    cycle, stream = divmod(index, len(streams))
    epoch, offset = divmod(cycle, len(streams[stream]))
    return dict(streams[stream][offset], stream=f"live{stream}_epoch{epoch}")


async def arrivals(client, rate, seconds, read, ingest, replay, streams=None):
    samples = {path: [] for path in SLOS}
    paths = list(samples)
    start = perf_counter()

    async def send(path, due, index):
        await asyncio.sleep(max(0, due - perf_counter()))
        try:
            if path == "/monitor/run":
                payload = live_payload(streams, index) if streams else replay
                response = await client.post(path, headers=ingest, json=payload)
            else:
                response = await client.get(path, headers={} if path == "/health" else read)
            code = str(response.status_code)
            if path == "/monitor/run" and code == "200":
                if response.json()["risk"]["status"] != "AVAILABLE":
                    code = "risk_unavailable"
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            code = type(exc).__name__
        samples[path].append(((perf_counter() - due) * 1000, code))

    count = rate * seconds
    await asyncio.gather(*(send(paths[i % len(paths)], start + i / rate, i // len(paths))
                           for i in range(count)))
    elapsed = max(seconds, perf_counter() - start)
    report = {path: evaluate(rows, elapsed, SLOS[path]) for path, rows in samples.items()}
    passed = all(row["pass"] for row in report.values())
    print(json.dumps(dict(workload="live" if streams else "replay",
                          offered_rps=rate, seconds=seconds, completed_rps=round(count/elapsed, 3),
                          limits=SLOS, results=report, passed=passed)), flush=True)
    return passed


async def run(port, spans, payloads, probe=False, rate=None, seconds=120):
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
        if rate:
            return await arrivals(client, rate, seconds, read, ingest, replay, payloads)
        if probe:
            # Hold database contents fixed. Pause outside each request timer.
            for pause in (0, .3, .3, 0):
                await phase(f"read-pause-{pause}", 15, None, pause)
            return
        await phase("reads", 40, None)
        await phase("replay", 40, [[replay] * 40] * 4)
        await phase("live", 20, payloads)


def verify_live(url, expected):
    with psycopg.connect(url) as conn:
        counts = conn.execute("""
            SELECT count(DISTINCT r.id), count(DISTINCT r.source),
                   count(DISTINCT a.id), count(f.name)
            FROM monitoring_runs r LEFT JOIN alerts a ON a.run_id=r.id
            LEFT JOIN feature_drift_results f ON f.run_id=r.id
            WHERE r.source LIKE 'batch:live%'
        """).fetchone()
    print("live runs, streams, alerts, features", counts)
    epochs, tail = divmod(expected, 80)
    if counts != (expected, epochs * 4 + min(tail, 4), expected, expected * 7):
        raise RuntimeError("Incomplete live persistence")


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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rps", type=int, help="Constant total arrivals/s across four routes")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--live", action="store_true", help="Use real 200-row batches with --rps")
    mode.add_argument("--read-probe", action="store_true",
                        help="Compare paced and unpaced reads on an unchanged database")
    args = parser.parse_args()
    if args.live and args.rps is None:
        parser.error("--live requires --rps")
    if args.rps is not None and not (args.rps > 0 and 4 <= args.rps * args.seconds <= 10000):
        parser.error("Schedule 4 to 10000 requests at a positive rate")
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
            payloads = batches() if args.live or not (args.read_probe or args.rps) else None
            passed = asyncio.run(run(port, spans, payloads, args.read_probe, args.rps, args.seconds))
        if args.live:
            verify_live(url, args.rps * args.seconds // 4)
        if args.rps and not passed:
            sys.exit(1)
        if not args.read_probe and not args.rps:
            verify(url)

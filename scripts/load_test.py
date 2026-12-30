"""Closed-loop benchmark. Writes monitoring runs to a disposable local API."""
import argparse
import asyncio
import json
import math
import os
from collections import Counter
from time import perf_counter

import httpx


def summarize(samples, elapsed):
    times = sorted(ms for ms, _ in samples)
    codes = Counter(code for _, code in samples)
    n = len(times)
    if not n:
        raise RuntimeError("Insufficient duration to sample every endpoint")
    return dict(requests=n, rps=round(n / elapsed, 3), statuses=dict(codes),
                error_pct=round(100 * (n - codes["200"]) / n, 5),
                **{f"p{p}_ms": round(times[math.ceil(n * p / 100) - 1], 3)
                   for p in (50, 95, 99)})


async def benchmark(port, env, seconds=120, clients=4):
    if seconds < 1 or clients < 1:
        raise ValueError("Duration and concurrency must be positive")
    read = {"X-API-Key": env["DRIFTWATCH_READ_API_KEY"]}
    ingest = {"X-API-Key": env["DRIFTWATCH_INGEST_API_KEY"]}
    routes = [
        ("GET", "/health", {}),
        ("GET", "/metrics", dict(headers=read)),
        ("GET", "/monitor/runs?limit=10", dict(headers=read)),
        ("POST", "/monitor/run", dict(headers=ingest, json={
            "scenario": "normal", "window": 1, "labeled_mode": True})),
    ]
    samples = {path: [] for _, path, _ in routes}
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",
                                 trust_env=False, timeout=30) as client:
        for method, path, kwargs in routes:
            response = await client.request(method, path, timeout=120, **kwargs)
            response.raise_for_status()
            if method == "POST" and response.json()["risk"]["status"] != "AVAILABLE":
                raise RuntimeError("Labeled model replay unavailable")

        async def cycle(i):
            while perf_counter() < start + seconds:
                method, path, kwargs = routes[i % len(routes)]
                t = perf_counter()
                try:
                    result = await client.request(method, path, **kwargs)
                    code = str(result.status_code)
                except httpx.HTTPError as exc:
                    code = type(exc).__name__
                samples[path].append(((perf_counter() - t) * 1000, code))
                i += 1

        start = perf_counter()
        await asyncio.gather(*(cycle(i) for i in range(clients)))
        elapsed = perf_counter() - start
    samples["all"] = [sample for group in samples.values() for sample in group]
    # A fast 429 must never look like a faster successful monitoring write.
    for key in ("/monitor/run", "all"):
        accepted = [sample for sample in samples[key] if sample[1] == "200"]
        if accepted and len(accepted) != len(samples[key]):
            samples[key + " (200 only)"] = accepted
    print(json.dumps(dict(seconds=seconds, clients=clients, elapsed=round(elapsed, 4),
                          results={k: summarize(v, elapsed) for k, v in samples.items()})),
          flush=True)
    return sum(code != "200" for _, code in samples["all"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--clients", type=int, default=4)
    parser.add_argument("--allow-writes", required=True, action="store_true")
    args = parser.parse_args()
    raise SystemExit(int(bool(asyncio.run(benchmark(args.port, os.environ,
                                                   args.seconds, args.clients)))))

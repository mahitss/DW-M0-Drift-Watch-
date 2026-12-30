# DW-M020 · Load and database recovery

**Verified locally** against DriftWatch v1.6.0 serving code at c6d09df,
Python 3.12.13 on Windows and Docker PostgreSQL 16.16. No model changes.

## Reproduce

From the repository root with the locked app environment, Docker, the UCI
hourly data and both trusted serving artifacts available, run

```sh
python scripts/pg_backup_restore_check.py --load 120
```

Omit --load for just the recovery fixtures and restore. The script starts
a disposable postgres:16-alpine container on a random loopback port
(measured image digest sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93).
It generates credentials and a database name, replaces inherited application
settings and uses Docker exec only in that new container for destructive
operations. The dump stays inside it. Cleanup removes the container and its
anonymous volume. The local HTTP webhook exception is confined to the drill.

For load alone against a disposable API, export DRIFTWATCH_READ_API_KEY and
DRIFTWATCH_INGEST_API_KEY matching its keys, then run
`python scripts/load_test.py --port 8000 --seconds 120 --clients 4 --allow-writes`.
This writes real runs and can trigger configured webhooks.

## Measured HTTP results

Four asynchronous clients and one Uvicorn server thread shared a host
process. Each client cycled the four paths with a different starting path,
waiting for each response. One warm-up per route was excluded. Health was
public, metrics and history used read scope and replay used ingest scope.
The labeled normal window 1 warm-up returned AVAILABLE risk. OMP_NUM_THREADS
was 1. The drill raised the ingest cap from 30 to 600 per minute to measure
processing time. The run admitted work for 120 seconds and took 121.0749 s
including drain. RPS uses that full interval. Percentiles use nearest rank
on client elapsed milliseconds including response reads. Non-200 and
transport failures count as errors.

| Route | HTTP 200 | RPS | p50 ms | p95 ms | p99 ms | Errors |
|---|---:|---:|---:|---:|---:|---:|
| GET /health | 340 | 2.808 | 14.547 | 27.066 | 54.996 | 0% |
| GET /metrics | 341 | 2.816 | 26.345 | 56.283 | 96.241 | 0% |
| GET /monitor/runs?limit=10 | 342 | 2.825 | 61.925 | 93.539 | 144.969 | 0% |
| POST /monitor/run | 343 | 2.833 | 1191.349 | 2011.034 | 2543.256 | 0% |
| **All** | **1366** | **11.282** | **49.142** | **1458.637** | **2177.829** | **0%** |

Writes dominate the tail. The server serializes replay evaluation and
persistence under its writer lock. Closed-loop traffic slows as responses
slow. This single two-minute loopback sample cannot establish saturation,
production SLOs, multi-host throughput or long-term stability.

## Recovery evidence

Two missing-value CSV pairs triggered CRITICAL alerts before warm-up.
The first was resolved through the API. A local HMAC-checking receiver
returned 204 then deliberately returned 503 for the second. The retry
worker stayed off. Those outbound calls are separate from measured API traffic.

After graceful API shutdown, pg_dump -Fc and archive catalog inspection took
0.959 s. Dropping the database, recreating it, checking for zero public
tables and running single-transaction pg_restore took 1.603 s. The table
checks below ran before API restart. Every ordered row was serialized with
sorted JSON keys and hashed per table with SHA-256.

| Table | Before | Restored | Digest |
|---|---:|---:|---|
| monitoring_runs | 346 | 346 | Match |
| feature_drift_results | 2412 | 2412 | Match |
| alerts | 346 | 346 | Match |
| model_registry | 2 | 2 | Match |
| webhook_deliveries | 2 | 2 | Match |

Both ID sequences retained last_value 346 and is_called true. Both snapshots
had 344 unresolved INFO rows and one resolved and one unresolved CRITICAL.
The queue retained one DELIVERED (204) and one PENDING (503), each with one
attempt, including retry timestamps and error fields. The restarted API
passed /ready and returned 346 runs (343 measured, one warm-up, two fixtures).

This tests logical database loss with an intact cluster. Off-host recovery,
role recreation, point-in-time recovery and production RTO/RPO remain open.
Caddy 2.11.9 returned `Valid configuration` for the [TLS blueprint](PRODUCTION_DEPLOYMENT.md).
An isolated Caddy container with DW_API_DOMAIN=api.localhost returned HTTP
308 on /metrics. Python verified the temporary CA chain and hostname over
TLS 1.3. GET /metrics, /webhooks/deliveries, /grafana and /prometheus each
returned 404 with HSTS max-age=31536000 and nosniff. Windows curl could
not establish local CA revocation status. No public CA or upstream was
involved in this edge check. Reserve localhost for the internal listeners.
Public TLS and external isolation require staging verification. Level 3 remains
appropriate pending those checks and representative longer load tests.

## DW-M021 · POST /monitor/run profiling

The labeled normal replay repeats a fixed scenario. Reference fitting, model
loading and batched feature inserts were already shared or batched. Rebuilding
the same windows inside the writer lock cost 945.669785 ms per warm evaluation
on average, including inference and explanation. The optimized path deep-copies
a previously computed evaluation in 0.427170 ms on average. The cache belongs
to one Monitor, keyed by scenario, window and label mode (at most 120 entries).
Restart after replacing artifacts or configuration. Each first use still
evaluates the full prefix with its alert history. Live batches bypass the cache.

Run `python scripts/profile_monitor.py` in the environment above. For the
baseline, use the same profiling script with backend/service.py from f3c2836.
The harness measures one cold request followed by 20 sequential warm requests
over real HTTP and PostgreSQL 16.16. It uses an admin key, with hooks disabled.
Numbers are arithmetic means in milliseconds. Nested spans are subtracted
from the enclosing stage. Zero indicates no call. These are separate from
the four-client benchmark and include instrumentation overhead.

| Exclusive stage | Before ms | After ms |
|---|---:|---:|
| Historical state read (stream only) | 0 | 0 |
| Reference lookup | 0.007885 | 0 |
| Scenario construction | 47.070885 | 0 |
| Feature engineering | 94.713525 | 0 |
| Model A prediction | 144.230660 | 0 |
| Feature drift tests and FDR | 242.835550 | 0 |
| Prediction KS | 6.939665 | 0 |
| Isolation Forest scoring | 72.727305 | 0 |
| Model B prediction including attribution calls | 38.842660 | 0 |
| Explanation excluding predictions | 30.220050 | 0 |
| Alert engine update | 0.024105 | 0 |
| Remaining evaluation including thread limits or cache copy | 268.057495 | 0.427170 |
| Insert runs, features and alerts including serialization | 136.139925 | 99.413215 |
| Writer lock, transaction setup, commit and remaining record_run | 256.586330 | 67.905365 |
| Webhook notification check | 0.003015 | 0.002695 |
| HTTP, scheduling and remaining client time | 22.144780 | 13.811245 |
| **Total** | **1360.543835** | **181.559690** |

Cold reference initialization including training inference and forest fit
was 3378.3915 ms before and 4753.2848 ms after. No cold-start improvement
is claimed. Transaction time varied despite unchanged database code.
Both profiles produced 21 runs with seven feature rows each. The SHA-256
of ordered joined run, state, alert and feature values excluding creation
timestamps was identical in both runs
(`acbd313b29021ee361cb252d40e85cf713266e9947fe064aff6981618b4a2fb9`).
The cache never contains IDs or creation times. Every replay still goes
through scoped authorization, admission, a new atomic insert and notification.

### Four-client comparison

The original DW-M020 run above and DW-M021 used the same
`python scripts/pg_backup_restore_check.py --load 120` workload from
scripts/load_test.py, a 600/min ingest cap and PostgreSQL 16.16. The
optimized run lasted 120.6633 s including drain. All 1,365 requests
succeeded. A post-processing change reports successful-only timings
separately if any requests fail.

| Metric | DW-M020 | DW-M021 |
|---|---:|---:|
| POST /monitor/run p50 ms | 1191.349 | 492.483 |
| POST /monitor/run p95 ms | 2011.034 | 1224.884 |
| POST /monitor/run p99 ms | 2543.256 | 1647.678 |
| Successful measured writes | 343 | 342 |
| Overall RPS | 11.282 | 11.312 |
| Overall error rate | 0% | 0% |
| GET /health p95 ms | 27.066 | 386.500 |
| GET /metrics p95 ms | 56.283 | 547.810 |
| GET /monitor/runs p95 ms | 93.539 | 527.604 |

Replay p50, p95 and p99 fell 58.66%, 39.09% and 35.21%. Overall throughput
was nearly flat. Read latency increased substantially. These runs took
place at different times and host conditions varied (even the independent
drop/recreate/restore took 46.977 s versus 1.603 s). The data cannot isolate
the cause of the read slowdown. Repeat interleaved runs on a dedicated host
before setting an SLO. The measured replay gains do not apply to unique
live batches or first requests for a key.

Recovery again matched all five table hashes, including 345 runs, 2,405
features, 345 alerts, two registry entries and two deliveries (one DELIVERED,
one PENDING). Both sequences and the restarted API total matched.

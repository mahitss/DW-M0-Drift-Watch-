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

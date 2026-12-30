# DriftWatch v1.7.0 — Faster monitoring and tested PostgreSQL recovery

## Since v1.6.0

- **Faster live batches.** Four PostgreSQL 16.16 trials with 200-row
  batches measured 26.1% lower p50, 28.4% lower p95 and 31.5% lower p99
  for live writes. Mixed throughput rose 25.8%. The 5,760 measured requests
  succeeded and normalized live records matched across all trials.
- **Faster scenario replays.** Repeated frozen scenarios reuse their evaluation.
  Each request still persists its own results and runs the webhook check.
- **Reproducible load tests.** The initial two-minute run served 1,366 requests
  without errors. A fixed-arrival probe now measures health latency, worker
  dispatch and database checkout separately.
- **Recovery evidence.** A PostgreSQL 16.16 dump, database drop, recreation
  and restore preserved all five table hashes, including resolved alerts and
  pending webhook retries. The restarted API reported all 346 runs.
- **TLS blueprint.** A Caddy configuration adds HTTPS, HSTS and loopback-only
  observability listeners. Local TLS checks passed.
- **Regression suite.** 200/200 tests passed locally with PostgreSQL enabled.

## Quickstart

With Docker and trusted data and models in place, run from the repository root.

```sh
docker compose build api
docker compose up -d --wait
```

Open the dashboard at http://127.0.0.1:8501 and check API readiness at
http://127.0.0.1:8000/ready. For first-time setup see the [README](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/v1.7.0/README.md).

## Limits

These local results are means of trial percentiles, not production latency
guarantees. Health latency still varies. Public TLS, off-host recovery and
production SLOs require deployment-specific verification. Model A remains
frozen, LightGBM stays shadow-only and Model B remains **EXPERIMENTAL**.

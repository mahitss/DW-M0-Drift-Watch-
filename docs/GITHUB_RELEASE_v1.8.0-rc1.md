# DriftWatch v1.8.0-rc1

This pre-release prepares DriftWatch for staging. It adds repeatable load
and recovery checks and a production Compose override. Public deployment
and Level 4 certification remain open.

## Changes since v1.7.1

- Fixed-arrival benchmarks now include queueing in latency and enforce p95,
  p99 and error budgets. The live-batch driver can run in a separate process.
  Two 120-second local trials passed at 8 mixed requests/s with an elevated
  test ingest limit. At 20 requests/s, writer contention exceeded the POST
  latency budgets. These results apply to the measured host.
- PostgreSQL 16.16 drills verify archive checksums, table contents and
  sequences. Local rotation is simulated. A separate synthetic recovery
  [passed across two hosted VMs](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52929642676).
- The production override enables the webhook retry worker, requires scoped
  credentials and keeps PostgreSQL, Prometheus and Grafana internal. Only
  Caddy publishes ports. CI checks the merged network and mount settings.
- The dependency recheck retained Pillow CVE-2026-137940 and Bandit B310.
  The application does not directly use ImageMath. Review both findings
  before public exposure.

## Verification and staging

Local PostgreSQL-enabled regression passed **216/216** with one existing
Starlette TestClient deprecation warning. Both Compose configurations
validated. Frozen Model A remains active, Model B remains **EXPERIMENTAL**
and LightGBM remains shadow-only.

Follow the [staging checklist](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/v1.8.0-rc1/docs/STAGING_CHECKLIST.md).
Verify public DNS, certificate issuance and renewal, least-privilege database
access, scoped key rotation, signed webhook retries and private dashboards.
Restore a retained production backup in isolation and run a longer load test
from a separate host before go-live.

[Full comparison](https://github.com/mahitss/DW-M0-Drift-Watch-/compare/v1.7.1...v1.8.0-rc1)

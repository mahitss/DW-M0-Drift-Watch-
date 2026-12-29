# DW-M007.1 | Access, history and persistence

This branch hardens the v1.0.0 local release. Model A and experimental Model B
remain unchanged. It does not confer production approval.

## Access

Generate a random printable ASCII secret using a secret manager. Set
`DRIFTWATCH_API_KEY` in the environment of the API process before startup and
restart it after rotation. The server rejects an explicitly empty or malformed
setting. With the variable absent, startup emits a JSON warning, health returns
auth_enabled=false and access is open. This mode is for isolated local use.

Send the key in the **X-API-Key** header only. An absent header returns 401.
Wrong or duplicate keys return 403. The server compares bytes using
`hmac.compare_digest`. Both writes and all model, history, drift, alert and
risk reads require the key when enabled. The schema, docs and probes are public.
For example, in PowerShell with the key already injected:

```powershell
$headers = @{ 'X-API-Key' = $env:DRIFTWATCH_API_KEY }
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/monitor/runs?limit=10&offset=0' -Headers $headers
```

The dashboard can use a server-side environment key or prompt each session
with a password field. Compose deliberately forwards the environment key to
the API only. A dashboard with its own environment key grants its users that
key's authority. Restrict dashboard access accordingly. Requests supply headers
individually, without storing credentials on the shared HTTP client.

## Operational contract

- GET /health returns HTTP 200 with file presence and authentication mode.
  GET /ready additionally checks database connectivity using SELECT 1 and
  returns 503 if the database, CSV or either model file is unavailable.
  Readiness checks presence, not inference correctness. Initial database
  schema creation must succeed before the process accepts traffic.
- GET /monitor/runs and GET /alerts now return an object containing items,
  total, limit and offset. Clients expecting arrays must read items. Results
  are newest first. The default limit is 50, valid limits are 1–200 and offset
  starts at 0. Invalid bounds return 422. Concurrent inserts can move offsets.
- POST /monitor/run admits 30 requests per peer address per rolling 60 seconds.
  Set DRIFTWATCH_RATE_LIMIT_PER_MIN to a positive integer before startup.
  Auth failures do not consume quota. Invalid submissions after authorization
  do. A 429 response includes Retry-After in seconds. Expired addresses are
  reclaimed on subsequent traffic. The lock and counters are process-local.
  Dashboard sessions behind one client or proxy may share quota.
- Each HTTP response carries a generated X-Request-ID. JSON records include
  UTC timestamp, method, route template, status_code, latency_ms and request_id.
  Headers, query strings, payloads and exception details are excluded. Use
  `--no-access-log --no-proxy-headers` with Uvicorn as in the container commands.
  Review any upstream request logging separately.

## PostgreSQL 16

SQLite remains the default at artifacts/driftwatch.db. The application extra
and requirements.lock include Psycopg 3 with binary wheels. Reinstall locked
dependencies and rebuild the local image before switching. SQLAlchemy uses
pool_pre_ping and hides statement parameters. The postgres profile uses a
named volume and a loopback port (DRIFTWATCH_PG_PORT defaults to 5432).
Supply POSTGRES_PASSWORD through the environment before running these commands.
Use a URL-safe random value or percent-encode the password in DATABASE_URL.

```powershell
docker compose build api
docker compose --profile postgres up -d --wait postgres
$env:DATABASE_URL = "postgresql+psycopg://driftwatch:$([uri]::EscapeDataString($env:POSTGRES_PASSWORD))@postgres:5432/driftwatch"
docker compose --profile postgres up -d --wait api dashboard
```

A host API uses 127.0.0.1 and the published port instead of postgres:5432.
The profile alone does not change the backend URL. Use a fresh database or
perform a separate migration. The built-in bootstrap account is intended for
local checks. Limit privileges before shared use. Keep secrets out of Git,
screenshots, diagnostic dumps and rendered Compose output.

## Evidence

```text
pytest -v
================== 87 passed, 1 warning in 155.76s (0:02:35) ==================
```

All 78 existing tests and nine new cases ran under isolated Python 3.12.13.
The warning concerns Starlette's HTTPX TestClient deprecation. Python compilation
passed for the five changed backend modules and dashboard/app.py. PyYAML
parsed Compose and CI. Both default and postgres-profile Compose configurations
passed docker compose config --quiet.

**PostgreSQL 16 — VERIFIED locally.** Run `pytest -v tests/postgres_check.py`
separately with Docker, the local dataset and trained artifacts. This opt-in
test generates an ephemeral credential and uses a dedicated Compose project
and volume. Its cleanup removes only that project's container and volume.

The first attempt got HTTP 503 immediately after restart with dynamic port
publication. The final check reserves a loopback port for the test, verifies
its mapping across restart and allows up to 60 seconds for readiness.
It checks PostgreSQL major version 16, the registry and a labeled concept
replay, resolves the alert, restarts PostgreSQL and verifies the running API
can read the run again. A fresh application session then confirms the run,
seven feature results, risk probability and resolution persisted.

```text
tests/postgres_check.py::test_postgres_restart PASSED                    [100%]
======================== 1 passed, 1 warning in 58.39s ========================
```

Streamlit AppTest against a temporary authenticated loopback API exercised
the sidebar password field, five tabs, a real run, paginated history and
alert resolution. This was a local application test, not browser E2E.
The PostgreSQL check ran the Python application on the host against the
Compose database. A full rebuild of the API and dashboard images and hosted
CI for this branch remain unverified.

## Remaining limits

Shared-key access has no identities, roles, automatic rotation or TLS. In-memory
limits reset on restart. PostgreSQL compatibility does not address multi-worker
stream serialization, migrations, backups, load or failover. Keep a single
API worker and trusted network. Independent failure logs, calibration review
and evaluation on new data remain necessary before using Model B operationally.

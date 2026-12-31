# Deployment checklist for DriftWatch

For the containerized Caddy override, use the [staging checklist](STAGING_CHECKLIST.md).
The host installation below is a separate deployment option.

## TLS edge

Run [Caddy](../ops/caddy/Caddyfile) **on the host** with the Compose loopback
ports. Set DW_API_DOMAIN to a dedicated public DNS hostname in the Caddy
service environment. Allow inbound TCP 80 and 443 only for this service.
Persist Caddy's data directory and restrict its private keys to the service.
Confirm domain ownership, DNS, certificate issuance and renewal in staging
before enabling the one-year HSTS policy. Use a separate staging hostname.

```sh
export DW_API_DOMAIN=api.example.com  # replace before deployment
caddy validate --config ops/caddy/Caddyfile
caddy run --config ops/caddy/Caddyfile
```

- Require scoped keys before exposing the API. Verify HTTP redirects, trusted
  HTTPS, HSTS, nosniff, unauthenticated 401 on /monitor/runs and 404 on
  /metrics and /webhooks/deliveries from outside. Only listed paths pass.
- Keep Streamlit (8501), PostgreSQL, admin actions and metrics private.
  With the observability profile, Prometheus scrapes the API internally.
  For operator access, tunnel host loopback ports 9443 (Prometheus) and
  9444 (Grafana) over SSH. Connect to https://localhost on those ports
  with the verified Caddy internal CA trusted. Keep Grafana login enabled.
  Restrict local users and verify no direct upstream ports are reachable externally.
- [Caddy forwarding](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#defaults)
  supplies client addressing and passes X-API-Key, 429 and Retry-After.
  Base Compose disables proxy headers. Its ingest limiter therefore shares
  a peer budget across clients (default 30/minute per process per peer).
  For per-client attribution, isolate Caddy on a dedicated path to the API
  and replace --no-proxy-headers with --proxy-headers and
  --forwarded-allow-ips=<exclusive-proxy-IP> in the Uvicorn command.
  Never trust a shared Docker gateway or wildcard. See
  [Uvicorn settings](https://uvicorn.dev/settings/). Test forged forwarding
  headers, independent clients and throttling. Enforce aggregate limits at
  a shared edge before scaling out. This file adds no global rate limiter.

## Operations

- Inject distinct read, ingest and admin keys, DB credentials and webhook
  signing secrets from a secret manager. Rotate quarterly and on exposure.
  Coordinate cutover with clients, Prometheus and the receiver, restart
  affected services and verify old keys fail. Keep credentials out of logs.
- Start with one retry worker at 15 seconds. Alarm on overdue pending rows,
  exhausted deliveries and receiver errors. Measure backlog before increasing
  workers. Deduplicate by run ID at the receiver. Keep HTTPS checks enabled.
- Take encrypted nightly custom dumps plus role/config backups, keep 30 days
  off-host and drill monthly in isolation. Define recovery objectives with
  owners. For tighter loss limits use [base backups and continuous WAL archiving](https://www.postgresql.org/docs/16/continuous-archiving.html).
  During recovery fence writes and workers, restore into a clean instance,
  compare counts, digests, sequences and queue state, reconcile external
  deliveries, then reopen traffic. See [local evidence](LOAD_AND_DR_REPORT.md).
- Recheck [security triage](SECURITY.md) before rollout, including the Pillow
  ImageMath advisory and fixed-URL ingestion B310 finding. Re-run dependency
  and static scans, patch and retest. Model B remains EXPERIMENTAL.

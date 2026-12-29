# DriftWatch v1.6.0 — Monitoring and observability

Since v1.3.1, DriftWatch has added scoped access, durable notification
delivery and an optional observability stack. The frozen serving models
remain unchanged.

## Highlights

- Compare reference and current CSVs at `POST /monitor/compare`. This
  existing workflow now supports ingest-only keys and was exercised under
  concurrent reads and writes.
- Choose admin, read or ingest API keys. Protect Prometheus scrapes with
  a read key supplied through a Compose secret.
- Persist WARNING and CRITICAL webhook deliveries in SQLite or PostgreSQL.
  Retry manually or enable the background worker. Delivery retains SSRF
  controls, DNS pinning, HTTPS defaults, disabled redirects and optional
  HMAC-SHA256 signatures. Receivers should deduplicate by run ID.
- Scrape `/metrics` and explore five provisioned Grafana panels with
  `docker compose --profile observability up -d --wait --wait-timeout 1100`.
  Grafana stores its SQLite database on a named volume.
- Review the Tesla T4 benchmark in **Performance & Model A**. LightGBM
  scored 30.5489 test MAE versus 30.7463 for frozen Model A (−0.64%).
  LightGBM remains shadow-only. Model B remains **EXPERIMENTAL**.

## Verification and limits

- **193/193 local tests passed** with PostgreSQL 16.16 enabled. The
  two-worker smoke test verified 18 successful requests, 12 stored runs
  and 12 distinct alerts. One Starlette deprecation warning remains.
- DW-M017 verified Grafana restart persistence and all five panels in
  headless Chromium on an initialized account. A first visit can log a
  Grafana page-history 404.
- Security triage identified Bandit B310 in the fixed HTTPS UCI downloader
  and CVE-2026-137940 in Pillow. No patched Pillow release was listed at
  review time. DriftWatch does not directly use ImageMath.

For a local deployment, rebuild the shared image with `docker compose build api`
and configure the read key and Grafana password before starting the profile.
Keep the services on trusted networks. Public deployment requires additional controls.

[Setup](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/v1.6.0/README.md) · [Security](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/v1.6.0/docs/SECURITY.md) · [Full comparison](https://github.com/mahitss/DW-M0-Drift-Watch-/compare/v1.3.1...v1.6.0)

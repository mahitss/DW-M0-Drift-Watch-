# DriftWatch v1.8.0-rc1 | EOS v1.0 Engineering Release Report

## DW-M035 | Local API behind the IPv6 certificate probe

**Level 3 retained.** Google Cloud showed no linked billing account for
DriftWatch Staging and no account in the billing list. Public deployment,
public issuance and renewal remain unverified. No paid resources enabled.

On 2027-01-01, `python scripts/acme_rehearsal.py --ipv6 --api` exited 0
with the local `driftwatch:1.8.0-rc1` image, ephemeral SQLite and read-only
model and dataset mounts. The temporary Caddy configuration forwarded
only /health to FastAPI. Before and after automatic renewal, /health
returned 200 with status ok and authentication enabled, /tls-probe
returned 204 and /metrics returned 404. Health checks file presence only.

Pebble issued private IPv6 test leaves 4BDA1F1206BC07A6 and 47BB81671F975423
expiring at 16:54:28 and 16:54:33 UTC respectively. The client verified
the IP SAN through loopback, a changed fingerprint and Caddy's renewal log.
The production edge and the standalone public TLS probe were unchanged.

## DW-M034 | IPv6 certificate rehearsal without DNS

**Level 3 retained.** Google Cloud showed no available billing account.
No VM was provisioned. Public trust, external reachability and public
renewal remain unverified. No DNS provider is needed for this probe.

On 2027-01-01, `python scripts/acme_rehearsal.py --ipv6` exited 0.
The pinned Caddy image used Pebble's shortlived profile on a private
Docker IPv6 address. The client connected through a loopback port and
verified the IP against the test chain. Both certificates passed
`/tls-probe` (204) and `/metrics` (404). Caddy logged automatic renewal.

| Leaf | Serial | Expiry UTC | SHA-256 |
|---|---|---|---|
| First | 1BFA2E3772FEBD4B | 16:45:52 | ad9455d719d7c47ca1ee124ba7f5199432b6c9faeae05fb2a8a3266ed5da283f |
| Renewed | 2E2B4E054134805B | 16:46:52 | 552c96757b9888ed5ce636d64ccb5e4177c04cefb131b6acbfdd5f05dc1cb41f |

## DW-M033 | Local ACME renewal verified, public staging pending

**Level 3 retained.** No authenticated VM or DNS account was available.
No dedicated public deployment, public certificate or public renewal was
verified. See the [staging checklist](STAGING_CHECKLIST.md) for the
conditional zero-cost setup and independent public checks.

On 2027-01-01, `python scripts/acme_rehearsal.py` exited 0 with Caddy
2.11.9 and a private Pebble ACME directory. The rehearsal used
`stage.driftwatch.test` on loopback and temporary issuer and timing
overrides. Each TLS handshake verified the hostname and test chain.

| Leaf | Serial | Validity (UTC) | SHA-256 fingerprint |
|---|---|---|---|
| Initial | 241D94B4315C7A7C | 11:51:04–11:53:03 | 351ddd973c21335166a3c63324883806828112e69ce57182f4ad68a172e31af3 |
| Renewed | 5307F86234A5102F | 11:51:33–11:53:32 | 7bcb0fc1ad1fd0b2946b804724e091646463e1d145f7be286e51207f87a95c6c |

The same running Caddy instance logged successful renewal for this host.
Expiry advanced 29 seconds. The public-facing route rejected both
`/metrics` probes with HTTP 404. The upstream application was outside
this drill.

## DW-M032 | Public-path checks and remaining staging gate

**Partial, 2026-12-31 UTC.** Starting revision `399ac2483ea17637fef180414e079d95f7403b65`
differs from the published candidate only in two documents. No dedicated
staging hostname, domain control or remote deployment was configured.
Temporary public tunnels were used for synthetic checks. No production
credentials or real monitoring records were sent.

### Signed webhook and automatic retry

The real FastAPI lifespan and dispatcher ran with a fresh PostgreSQL 16.16
database. A TestClient submission to `POST /monitor/compare` produced
one synthetic CRITICAL alert. Outbound HTTPS went over a public Cloudflare
Quick Tunnel to a disposable receiver on the test host. The receiver
checked HMAC-SHA256 over the exact request bytes with a one-time secret.
The dispatcher used its normal DNS checks, address pinning and certificate
verification. Insecure delivery was disabled. The receiver was under test
control, so this verifies an external network round trip without testing
an independent vendor's integration.

| Check | Observed result |
| --- | --- |
| Receiver DNS and HTTPS | A and AAAA returned after an initial connection delay. TLS 1.3, Google Trust Services WE1. |
| Negative control | An invalid signature returned 403 before the real alert. |
| First attempt | Valid signature, deliberate 503. Queue remained PENDING with `http_503`. |
| Automatic retry | Worker polling every 15 s, first backoff 30 s. The second valid delivery arrived 45.641 s after the first. |
| Final state | DELIVERED after two attempts, HTTP 204, no error or next retry. A subsequent manual retry attempted zero deliveries. |

Both accepted requests had the same run ID and body SHA-256
`014153dff5d7727f804143ae174a2fdd42c4803878faa08a4d94a98fd34aff55`.
The receiver and tunnel were stopped. This single exercise does not
establish exactly-once delivery or recovery through a receiver outage.

### Temporary public DNS and Caddy origin

A second ephemeral [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
exposed only a health probe. The production Compose API, PostgreSQL and
Caddy services used the DW-M031 image and fresh volumes, with Caddy bound
only to loopback port 18443. The probe forwarded a fixed GET to the
origin and returned only status and a correlation ID.

- Public DNS for the temporary hostname resolved to 104.16.230.132,
  104.16.231.132 and 2606:4700:8392:4005:7539:99c:6810:e684. These are
  tunnel edge addresses. Do not use them as staging DNS targets.
- The edge negotiated TLS 1.3 with a trusted Google Trust Services WE1
  certificate expiring 2027-03-03 23:00:34 UTC. Public health returned
  200 and the same request ID as the origin (`8d49ed64e527488c887e6f63f7807651`).
  The probe rejected `/metrics` and `/monitor/runs` with 404.
- Caddy logged successful **local** issuance for `dw32.localhost`.
  The probe trusted only that project CA, verified DNS SAN and TLS 1.3,
  and checked HSTS max-age 31536000. Neither the Caddy admin endpoint
  nor other application routes were published.

**Public Caddy issuance remains unverified.** Cloudflare terminated public
TLS. A controlled staging hostname and a reachable ACME validation path
are still required. Follow the [staging checklist](STAGING_CHECKLIST.md)
and retain DNS answers, a successful public issuer event from Caddy,
the independently validated certificate chain, SAN and expiry, and a
renewal check. Keep Level 3 until the remaining deployment gates pass.

## DW-M031 | Published candidate on local production Compose

The [GitHub pre-release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.8.0-rc1)
was published with the pre-release flag set. Annotated tag object
`b46d51fd61d0d215386a96363a417f88080a8ad5` resolved to
`b531a1b4cd1cf99149e220aa6a06050c64a1149e`, the [successful CI commit](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/53006064389).
The Docker build used a clean detached checkout of that commit with
checksum-matched copies of the ignored artifacts and hourly CSV.
The API and dashboard ran the same locally built image,
`sha256:3b2ede11b4f2aa41565a015c80c4449d2e0d2663675646ac36ce26f80fe809da`.
Package metadata reported `1.8.0rc1`, OpenAPI reported `1.8.0-rc1` and
`pip check` found no broken requirements.

### Scope and access

The base and production Compose files validated with both observability
and dashboard enabled. The isolated project used fresh volumes and disposable
credentials. A temporary third file restricted Caddy's 80/TCP and 443/TCP
and UDP bindings to 127.0.0.1. Only Caddy published ports among the six
Compose services. A separate temporary loopback TCP relay let the unmodified
Playwright scripts and private probes reach the API, Streamlit, Prometheus
and Grafana. Browser results cover those internal paths. HTTPS probes
went directly through Caddy.

| Live check | Evidence |
| --- | --- |
| Caddy 2.11.9 | TLS 1.3 with verified local CA and DNS SAN `dw.localhost`. HTTP health redirected with 308. HTTPS health and readiness returned 200 with HSTS max-age 31536000 on health. |
| Edge access | Run history returned 401 without a key, 403 with ingest and 200 with read. Metrics, docs and webhook delivery history returned 404 at the edge. |
| API | Both models, dataset, auth and database ready. Retry worker enabled, insecure mode disabled. No receiver configured. LightGBM bundle VERIFIED and shadow-only. |
| Streamlit | Chromium 151.0.7922.34 authenticated, found six tabs, uploaded CSV, downloaded Markdown and JSON reports, compared two CSVs and checked the Wasserstein chart and anomaly summary. |
| PostgreSQL 16.16 | Initially empty. Runs 1 and 2 were custom_csv and custom_pair. Two alerts with distinct run IDs. One-row pages returned 2, 1, then empty. Pair report showed DRIFT on latency. |
| Prometheus 3.17.0 | promtool passed. Internal metrics returned 401/403/200 for missing/ingest/read keys. API target up. Sample showed 116 requests, 2 runs, 2 active alerts, max PSI 12.376338960343299 and 0 delivery attempts. |
| Grafana 13.4.1 | Database OK. Fresh Viewer then admin passed all five panels with zero browser or datasource errors. History and both quota requests returned 200. Temporary team and user removed. |

Bare `localhost` conflicted with the tagged Caddyfile's existing internal
listeners. An IP-only handshake also failed. For local reproduction use
`DW_API_DOMAIN=dw.localhost`, resolve it to loopback and trust the project's
Caddy root certificate in the verifying client only. No TLS bypass or
host trust-store change was needed. A running Caddy container alone was
insufficient evidence of a working HTTPS route.

### Restart and remaining scope

After stopping and starting all six services with volumes retained, the
same TLS, API authorization, pagination and report checks passed. The
Caddy root certificate file retained SHA-256
`1c27ba65c6c0e27f08e2e976a4687d95c73cc2f138d5db2a563a311376dcbee1`.
PostgreSQL retained both runs and both alerts. Prometheus scraped all five
metrics again. The process request counter read 28 after restart and the
four other values matched. Grafana retained the admin's Europe/Oslo
preference. A second fresh Viewer passed all five panels, history and
quota checks with zero browser or datasource errors.

PostgreSQL-enabled `pytest -v` in the detached checkout reported
`216 passed, 1 warning in 153.25s (0:02:33)`. The existing Starlette
TestClient deprecation remains. Model A, Model B, the Colab ZIP and
hour.csv retained their SHA-256 values. The temporary checkout,
relay, Compose containers, networks, five volumes and temporary
credentials were removed. Public DNS, ACME issuance and renewal, external
webhook delivery, production backups and remote load testing remain open.

## DW-M030 | Staging release candidate

The [candidate notes](GITHUB_RELEASE_v1.8.0-rc1.md) cover the changes since
v1.7.1. The source version, OpenAPI and both Compose files use 1.8.0-rc1.
The installed distribution uses the normalized Python version 1.8.0rc1.
CI checks both forms and verifies production network isolation.
The preceding [production Compose merge](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/53004753514)
passed at `00ed73a`.

Base observability, production and production with observability passed
Compose validation. PostgreSQL 16.16 regression reported
`216 passed, 1 warning in 181.28s (0:03:01)`. The warning concerns
Starlette TestClient with HTTPX. The locally built distribution passed
the package, API and Compose version checks.

Use the [staging checklist](STAGING_CHECKLIST.md) for
public TLS, role separation and backup verification. The original candidate
gate preceded the local DW-M031 deployment above. Evidence below for
v1.7.1 and earlier releases remains historical.

## DW-M027 | Published v1.7.1 verification

The [published release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.7.1)
and successful [CI run](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52806332631)
resolve to commit `11a4142453f8853fc16141f6b2bc00526426231d`.
The remote annotated tag object is `27593be0c5485816084c064a11dc284fe6c0f8b8`.
The build used a clean detached checkout and fresh Compose volumes with
the postgres and observability profiles. Both services serving the app used
local image ID `sha256:c6a7574c0aa6e534074fabd5bcffe56192a7d6059e63e5ba9f2eb77767d1f2f9`.
Installed package and OpenAPI versions both reported 1.7.1.

| Live check | Observed result |
| --- | --- |
| Streamlit and API | Both returned 200. Authenticated Chromium covered six tabs, CSV upload, Markdown and JSON exports, paired CSV comparison, Wasserstein chart and anomaly summary. |
| PostgreSQL 16.16 | Runs 1 (`custom_csv`) and 2 (`custom_pair`), two alerts for two distinct runs. One-row pages returned 2, 1, then empty. Run 2 reported DRIFT on latency. |
| Scoped scraping | Missing, ingest and read keys returned 401, 403 and 200 respectively on `/metrics`. |
| Prometheus 3.17.0 | promtool passed. Target `http://api:8000/metrics` was up. Initial snapshot had 126 requests, 2 runs, 2 active alerts, maximum PSI 12.376338960343299 and 0 webhook attempts. |
| Shadow bundle | VERIFIED, LightGBM, cuda, shadow only. No GPU training or promotion. |
| Grafana 13.4.1 | Database OK. Chromium 151.0.7922.34 visited as a fresh Viewer before the admin browser check. Both rendered 5/5 panels with zero browser or datasource errors. First history GET and both quota checks returned 200 with one dashboard and zero folders. |

The five panels cover request rate, monitoring runs, unresolved alerts,
latest maximum PSI and webhook attempts. The Viewer used the documented
account and team setup in `scripts/grafana_smoke.py --fresh`.

After restarting PostgreSQL, Grafana and the API, a second fresh Viewer
passed all five panels and the same history and quota checks with zero
browser or datasource errors. Grafana retained the admin's `Europe/Oslo`
preference. No smoke users or teams remained. Grafana logs showed no
403, 404, 409 or 501 status entries. Database rows, pagination, report,
readiness, shadow and key checks passed again. Prometheus was up with
the same run, alert, PSI and webhook values. The process request counter
reset and read 26 at the second sample.

With PostgreSQL enabled, `pytest -v` on the detached release reported
`201 passed, 1 warning in 178.67s (0:02:58)`. Starlette deprecated HTTPX
use in TestClient. SHA-256 checks for both frozen models, the Colab ZIP
and hour.csv matched before and after. The isolated containers, network,
volumes, test credentials and temporary checkout were removed.

## DW-M026 | v1.7.1 patch verification

The [patch notes](GITHUB_RELEASE_v1.7.1.md) cover the DW-M025 Grafana
onboarding fixes. Package metadata, FastAPI, both Compose image references,
the CI version gate and the PostgreSQL restart assertions target 1.7.1.
Observability Compose validation passed. With PostgreSQL 16.16 enabled,
the full local suite reported `201 passed, 1 warning in 192.69s (0:03:12)`.
The warning concerns Starlette TestClient and HTTPX. Model A, Model B and
the Colab ZIP retained their recorded hashes. The browser results below
are from DW-M025. A rebuilt 1.7.1 image was not tested in this patch gate.

## DW-M025 | Grafana first visit

**Verification after v1.7.0.** These changes follow DW-M024 on ae0452f.
The published v1.7.0 tag still has the original behavior documented below.
The isolated Compose project used the same pinned Grafana 13.4.1 image,
disk-backed SQLite, PostgreSQL 16.16, authenticated Prometheus and the
v1.7.0 application image. A labeled normal replay produced finite PSI.

### Reproduction and fixes

- A fresh login produced two page-history GET 404s and two quota GET 501s
  across the dashboard and list. The pinned client reads a per-user
  resource before its delayed first write. The [history helper](../ops/grafana/history.sh)
  creates empty history as the account itself before browser use. It runs
  for admin during Compose readiness and separately at Viewer onboarding.
  It never patches an existing record. A real one-entry history retained
  the same SHA-256 after container recreation.
- The quota API reported `overrides service not configured on resource server`.
  Enabling legacy quotas did not resolve it and was reverted. Grafana's
  [unified storage settings](https://github.com/grafana/grafana/blob/v13.4.1/pkg/setting/setting_unified_storage.go)
  and [resource client](https://github.com/grafana/grafana/blob/v13.4.1/pkg/storage/unified/client.go)
  use `overrides_path` to start the overrides service. A read-only empty
  mapping enables real folder and dashboard usage queries with no new
  enforcement policy.
- An unaffiliated Viewer passed both endpoints but received a separate
  403 on team search from the list. An ordinary team membership gave that
  account HTTP 200. The test assigns a temporary team and verifies Viewer
  role. No organization-wide permission changes or error filters were used.

### Clean-volume Chromium results

After Compose readiness and two scrapes, the first browser session used
`python scripts/grafana_smoke.py --fresh`. No browser warm-up was performed.
Playwright 1.62.0 checked numeric Prometheus responses, rendered panels,
history and the dashboard list, including HTTP and console failures.

```text
Headless Chromium 151.0.7922.34
Fresh Viewer / first browser visit
PASS Requests per second
PASS Monitoring runs
PASS Unresolved alerts
PASS Latest maximum PSI
PASS Webhook delivery attempts
First history GET 200
Quota dashboards 200 1
Quota folders 200 0
Browser / datasource errors 0
Temporary team removed
Temporary account removed
```

The default admin check also passed on first visit with zero errors.
The fresh-volume Grafana logs contained zero 403, 404, 409 or 501 status
entries at verification. No test accounts or teams remained. See the
[setup instructions](../README.md#optional-prometheus-and-grafana).
The helper targets the pinned default organization and alpha user-storage
API. Recheck on Grafana upgrades. Accounts created outside this flow still
need initialization. A Viewer without team membership may still see the
list-page team-search 403.

Compose configuration validation passed. A first regression run had one
loopback webhook timeout. The complete PostgreSQL-enabled rerun reported
`201 passed, 1 warning in 235.97s (0:03:55)` with unchanged timeouts.
The warning is the existing Starlette TestClient deprecation.

## DW-M024 | Published v1.7.0 live verification

The [published release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.7.0)
uses annotated tag object `08c32c8b790b14c4ebcedb2a7335c4f6c86ae026`.
The remote tag, detached checkout and [successful CI run](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52722778877)
all identify commit `3d763f93c0f9f809abc389bdda94aef1bfacf73c`.
This evidence commit is separate from the tested release.

### Build and authenticated workflow

Docker 29.9.3 and Compose v5.7.0 built the tagged Dockerfile in a clean
detached worktree. The package check reported no broken requirements.
Both application containers used image `driftwatch:1.7.0`, ID
`sha256:cf1689d51e4ba026f94926318b1ea15afe928bd5920274c6b3d2215ee7d7fb65`.
Installed package and OpenAPI versions both reported 1.7.0. The isolated
Compose project enabled postgres and observability with fresh volumes,
scoped credentials and external delivery disabled. No source overlays
or Compose overrides were used. Copies of hour.csv, both serving models
and the GPU ZIP matched the four SHA-256 values in DW-M019 below.

PostgreSQL 16.16 started with zero monitoring runs. Playwright 1.62.0
initially lacked its matching Chromium executable. After installing the
matching headless shell in a temporary directory, the unchanged tagged
`python scripts/browser_smoke.py` exited successfully.

```text
http://127.0.0.1:8000/health 200
http://127.0.0.1:8501 200
Authenticated Chromium / 6 tabs / CSV run #1
Overview driftwatch-1.md PASS
Drift DRIFT Alert INFO
Alerts driftwatch-1.json PASS
CSV pair #2 / DRIFT / Wasserstein chart / anomaly summary PASS
```

SQL showed runs 1 (custom_csv) and 2 (custom_pair) and two alerts on
distinct runs. Read-key pagination at limit one returned IDs 2, 1 and an
empty page with total two. The comparison JSON showed DRIFT on latency.
Readiness confirmed database and artifacts. The shadow endpoint returned
VERIFIED, LightGBM, cuda and shadow_only=true.

### Observability and persistence

Promtool validated the running configuration. The metrics endpoint returned
401 without a key, 403 with ingest scope and 200 with read scope. Prometheus
3.17.0 reported `http://api:8000/metrics` UP. Grafana 13.4.1 reported
database=ok and five provisioned panels. SQLite, WAL and shared-memory files
were present under /var/lib/grafana. An independently saved Europe/Oslo
user timezone served as a persistence marker.

**First-visit limitation.** Both initial Grafana smoke attempts rendered
all five panels but failed the strict error assertion on a page-history
404 and a console error. Docker Desktop was offline on resumption. Starting
it and bringing up the same project preserved the SQL records and timezone.
During a longer browser session, visiting the dashboard list produced
a history POST 201 followed by GET 200. Two quota usage requests on that
list returned HTTP 501. Those errors remain outside the clean panel check.
No errors were filtered from the tagged scripts.

The unchanged `python scripts/grafana_smoke.py` passed with the initialized
account. For the controlled restart, PostgreSQL and Grafana restarted first,
followed by the API after database health. Compose returned to readiness.
The same SQL rows, pagination, report, shadow status, five panels and
Europe/Oslo preference survived. Prometheus was UP at each sample.

| Prometheus sample | After Streamlit | After Docker recovery | After controlled restart |
|---|---:|---:|---:|
| driftwatch_requests_total | 93 | 16 | 5 |
| driftwatch_monitor_runs_total | 2 | 2 | 2 |
| driftwatch_active_alerts | 2 | 2 | 2 |
| driftwatch_latest_max_psi | 12.376338960343299 | 12.376338960343299 | 12.376338960343299 |
| driftwatch_webhook_deliveries_total | 0 | 0 | 0 |

The request counter resets with the API process and includes probes.
After the controlled restart a new browser process again reported

```text
Headless Chromium 151.0.7922.34
PASS Requests per second
PASS Monitoring runs
PASS Unresolved alerts
PASS Latest maximum PSI
PASS Webhook delivery attempts
Browser / datasource errors 0
```

To reproduce, use the DW-M019 procedure below with `v1.7.0` and a new
project name. Install the matching Playwright Chromium shell, start with
empty SQL history, run the Streamlit test, then allow two scrapes. Record
the first Grafana visit separately. Visit the dashboard list and wait for
history initialization before repeating the panel test and restart checks.

### Tagged regression and cleanup

The first test environment passed empty key variables, triggering the
expected blank-key rejection. With only the PostgreSQL test URL configured,
one run reported 199 passes and a worker readiness timeout. A complete
rerun in the detached worktree with unchanged timeouts and the two-worker
test enabled finished successfully.

```text
================= 200 passed, 1 warning in 160.30s (0:02:40) ==================
```

The warning concerns Starlette TestClient and HTTPX. The isolated containers,
network, volumes, credentials and worktree were removed. The temporary
Chromium installation was uninstalled. The local application image remains.

## DW-M023 | v1.7.0 release candidate

**Preparation snapshot.** The package, OpenAPI version, Compose images
for API and dashboard, CI version check and PostgreSQL restart assertions
target `1.7.0`. See the [release notes](GITHUB_RELEASE_v1.7.0.md)
and [load, health and recovery evidence](LOAD_AND_DR_REPORT.md).

DW-M020 restored all five tables after dropping and recreating a disposable
PostgreSQL 16.16 database. DW-M021 optimized repeated frozen scenario replays.
DW-M022 reduced mean trial live POST p95 by 28.4% and increased live-mix
throughput by 25.8% across four local trials. DW-M023 separately probes
health at fixed arrivals. No serving model or alert policy changed.

Local PostgreSQL 16.16 regression reported
`200 passed, 1 warning in 150.60s (0:02:30)`. The warning concerns
Starlette TestClient and HTTPX. The observability Compose configuration
validated. Across both probe runs, 1,600 health requests and 160 live
writes succeeded. Health made no DB checkouts. No worker saturation was
observed and the switch-interval control did not justify runtime tuning.

Historical sections below retain the versions actually tested. DW-M024
above records the subsequent publication and release-specific checks.

## DW-M019 | Published v1.6.0 live verification

**Release identity.** The [published release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.6.0)
uses annotated tag object `6de41da2070d4ad59e13d67222166cd0a5935203`
and commit `b76ca6d4b8b188c277b43d326f691aa321707b8e`.
[DriftWatch CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52575923972)
passed on that commit. The evidence update is separate from the tag.

### Build and isolation

The build used a clean detached tag worktree, Docker 29.9.3 and Compose
v5.7.0 with the `postgres` and `observability` profiles. Both application
containers ran the same locally built `driftwatch:1.6.0` image with ID
`sha256:2bd00ff7db4b093cfe372bf887b9e013fd94cbf05eae9aab14ff665b7e68e821`.
There were no source overlays, Compose overrides or in-memory database
substitutions. The installed package and OpenAPI each reported 1.6.0.
The image build reported `No broken requirements found.`

The first build was stopped for low host disk space. After clearing
approved package caches, the same tagged Dockerfile built successfully.
Docker Desktop was started again before testing. A dedicated Compose
project isolated the database, network and Grafana storage. Temporary
credentials scoped API access and protected the scrape. External webhooks
and the optional retry worker were disabled.

The tag excludes datasets and model weights. Local copies of the trusted
inputs were checked separately. These SHA-256 values identify the tested files.

| Input | SHA-256 |
| --- | --- |
| UCI hour.csv | `e03de4ee4ef4dc376ac6e04bf829673c6269e8eba5c60fa121640fa2f829504f` |
| Model A | `816f6d7e512d80958b4fbb7dcdbd4f3bb471508fa9b179b62eb36c976f3a814d` |
| Model B | `6e4d68f03b7a08fb220e7293fd9bf7d0b95e7d4ad0a5a3860c7630e7e7fc42b7` |
| Colab ZIP | `555638d72fcd573c5effe6f84ab9e71517c7c62088580ef2b8c5aa49496be660` |

### Streamlit and PostgreSQL

PostgreSQL reported 16.16 and zero monitoring runs before the test.
Playwright 1.62.0 ran the tagged `python scripts/browser_smoke.py` against
the live API and dashboard. The authenticated browser checked CSV upload,
report contents, comparison results and the absence of Streamlit exceptions.

```text
http://127.0.0.1:8000/health 200
http://127.0.0.1:8501 200
Authenticated Chromium / 6 tabs / CSV run #1
Overview driftwatch-1.md PASS
Drift DRIFT Alert INFO
Alerts driftwatch-1.json PASS
CSV pair #2 / DRIFT / Wasserstein chart / anomaly summary PASS
```

SQL returned `1|custom_csv` and `2|custom_pair` with two alerts for two
distinct run IDs. API pagination at limit one returned IDs 2, 1 and an
empty page. The JSON comparison report identified the latency feature.
The shadow endpoint returned VERIFIED, LightGBM, CUDA and shadow-only.
No GPU training or model promotion occurred.

### Prometheus and Grafana

Promtool validated the live Prometheus configuration. A request without
a key returned HTTP 401 and an ingest key returned 403 at `/metrics`.
The read-key target `http://api:8000/metrics` was UP. The first recorded
snapshot after the browser test contained the following samples.

```text
driftwatch_requests_total 98
driftwatch_monitor_runs_total 2
driftwatch_active_alerts 2
driftwatch_latest_max_psi 12.376338960343299
driftwatch_webhook_deliveries_total 0
```

The request counter is process-local and includes probes. Zero delivery
attempts are expected with webhooks disabled. A first visit to Grafana
13.4.1 returned 404 for uninitialized user history before Grafana created
that record with HTTP 201. A saved user timezone provides a persistence
marker independent of the provisioned dashboard.

### Restart and browser evidence

After restarting PostgreSQL and Grafana, the test waited for PostgreSQL
health, restarted the API and waited for Compose readiness. Direct SQL
and authenticated HTTP probes again showed both original runs, two
distinct alerts, the same report feature and correct pagination. The
Prometheus 3.17.0 scrape retained all four database-derived values. The
observed request count changed from 98 to 9 across the API restart.
Grafana stored its SQLite database and write-ahead log on a Docker volume
at `/var/lib/grafana`. The independent preference check produced the following output.

```text
before 13.4.1 database=ok panels=5 preference=Europe/Oslo prometheus=up
after 13.4.1 database=ok panels=5 preference=Europe/Oslo prometheus=up
```

The tagged `python scripts/grafana_smoke.py` ran after restart in a new
browser process with the initialized account. It required finite query
results and visible panel contents. It exited 0.

```text
Headless Chromium 151.0.7922.34
PASS Requests per second
PASS Monitoring runs
PASS Unresolved alerts
PASS Latest maximum PSI
PASS Webhook delivery attempts
Browser / datasource errors 0
```

### Reproduction

1. Check out `v1.6.0` into a clean worktree. Supply the trusted local data
   and artifacts above. Use a fresh project, free loopback ports and
   separate credentials following the [setup guide](../README.md).
2. Set `DATABASE_URL` to the PostgreSQL service using host `postgres` and
   container port 5432. Set the matching `POSTGRES_PASSWORD`, the three
   scoped keys and `DRIFTWATCH_GRAFANA_PASSWORD`. Leave external delivery
   disabled. Use the same unique Compose project name for every command.
3. With both profiles selected, validate configuration, build the API,
   start PostgreSQL and wait for its health before starting the application
   services. The release uses one shared image for the API and dashboard.

   ```sh
   docker compose --profile postgres --profile observability config --quiet
   docker compose --profile postgres --profile observability build api
   docker compose --profile postgres --profile observability up -d --wait postgres
   docker compose --profile postgres --profile observability up -d --no-build --wait --wait-timeout 1200
   ```

4. Run the Streamlit smoke test against empty history. Wait for two
   scrapes, open Grafana and let the account initialize. Save a unique
   timezone. Restart the services in the order above, recheck SQL,
   history, target health and the timezone, then run the Grafana smoke
   test. Remove only the disposable project and its volumes.

### Regression and teardown

The detached tag checkout ran `pytest -v` under Python 3.12.13 and pytest
9.0.3. The opt-in PostgreSQL test used the host port of the live 16.16
service with its own temporary schema. The two-worker test passed.

```text
================= 193 passed, 1 warning in 175.26s (0:02:55) ==================
```

The warning was the existing Starlette TestClient HTTPX deprecation.
Both browser scripts ran separately from these 193 tests. The tracked
checkout stayed clean and the input hashes matched after testing.
The isolated containers, network, project volumes, temporary credential
file and worktree were removed. The local release image remains available.

**Scope.** This closes the release-specific image and browser gap in
DW-M018. It does not certify an external webhook receiver, backup restore,
sustained production load or anonymous access. The [security findings](SECURITY.md)
remain open. Model B remains **EXPERIMENTAL** and LightGBM remains shadow-only.

## DW-M018 | Release gate

The package, FastAPI metadata, both Compose image references, CI and
the separate PostgreSQL restart assertions agree on `1.6.0`.
The [release notes](GITHUB_RELEASE_v1.6.0.md) cover changes since v1.3.1.
The local run used Python 3.12.13, pytest 9.0.3 and PostgreSQL 16.16
with the two-worker test enabled.

```text
================= 193 passed, 1 warning in 120.58s (0:02:00) ==================
```

The warning concerns Starlette TestClient and HTTPX. The observability
Compose configuration validated with exit 0. The frozen Model A, Model B
and Colab ZIP checksums were unchanged. No fresh release-image build,
restart test or browser run is claimed for this metadata update.
An annotated tag requires a green DriftWatch CI run on the exact main commit.

## DW-M017 | Disk-backed observability

**DW-M016 APPROVED** at `4f882f496b50960efbf8a3facf5e0bfe471ea8ea`.
The [merge CI run](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52568092116)
passed. At the start of DW-M017 no v1.6.0 tag existed.
See [security triage](SECURITY.md) and [architecture and demo](ARCHITECTURE_AND_DEMO.md).

### Cold-start diagnosis

The DW-M016 probe stopped after 60 attempts while Grafana still logged
successful migrations. There was no observed permission denial. The old
Compose configuration had no Grafana health probe, so container startup
could be mistaken for readiness. In DW-M017 the Grafana process wrote
`grafana.db`, `grafana.db-wal` and `grafana.db-shm` under the named
`grafana_data` volume. Dashboard definitions remain read-only.

| Grafana 13.4.1 event | Measured duration |
| --- | ---: |
| Initial primary migrations, 732 performed | 50.943734225 s |
| Initial secret-store migrations, 37 performed | 5.843092457 s |
| Initial plugin loading, 49 plugins | 7m9.713648118s |
| Restart primary migrations, 0 performed, 732 skipped | 2.555664 ms |

Plugin loading alone exceeded the old nominal three-minute polling window.
Slow initialization explains the timeout. The separate effect of WAL on
speed was not isolated. The new probe checks the HTTP health endpoint for
database status `ok` and allows 15 minutes for cold initialization.

### Test setup

The isolated Compose project used the observability profile, pinned monitoring
images and the committed Grafana storage configuration without overrides.
The application services used the existing DW-M016 verification image,
the working backend mounted read-only, longer application startup grace
and a temporary API SQLite database. The API database was separate from
Grafana storage. This check did not build or certify a release image.

An authenticated comparison of two 205-row numeric CSVs shifted by 500
reported DRIFT and maximum PSI 12.376338960343299. Reproduce the comparison
using the [demo guide](ARCHITECTURE_AND_DEMO.md).

### Restart and rendering

`docker compose --profile observability config --quiet` exited 0. The test
started the profile with `up -d --no-build` and waited for health with
`up -d --wait --no-build --wait-timeout 1100`. A user preference written
through the Grafana API provided a persistence marker independent of file
provisioning. The probe read it before and after `restart grafana`, checked
the dashboard panel count and queried Prometheus target health.

```text
before database=ok panels=5 preference=Europe/Oslo prometheus=up
after database=ok panels=5 preference=Europe/Oslo prometheus=up
```

Grafana, API and Streamlit reported healthy. The Prometheus target was
`http://api:8000/metrics`. The admin account's first browser visit logged a
404 for `grafana-page-history` and a console error. A longer visit observed
Grafana create the missing record with HTTP 201. The clean result below
applies to a fresh Chromium process using that initialized account. It does
not claim an error-free first visit for new users. No errors were filtered
out of the dashboard check. A separate diagnostic visit to the dashboard
catalog surfaced HTTP 501 for Grafana's quotas API. That catalog route is
outside the direct dashboard test.

Playwright 1.62.0 checked visible panels, chart canvas, numeric stat text
and finite values in the actual datasource replies. The
[smoke script](../scripts/grafana_smoke.py) exited 0.

```text
Headless Chromium 151.0.7922.34
PASS Requests per second
PASS Monitoring runs
PASS Unresolved alerts
PASS Latest maximum PSI
PASS Webhook delivery attempts
Browser / datasource errors 0
```

The temporary Compose containers, network and Grafana volume were removed.
The restart check does not establish backup recovery or high availability.

### Regression and verdict

Python 3.12.13, pytest 9.0.3 and a separate Docker PostgreSQL 16.16
instance with the multi-worker test enabled produced the following result.

```text
================= 193 passed, 1 warning in 251.81s (0:04:11) ==================
```

The Starlette TestClient HTTPX deprecation remains. **Level 3 — Local
Research Complete.** Disk-backed observability is verified locally.
Level 4 still requires a release-aligned image, operational recovery and
sustained load evidence, managed access and a disposition for the
[two open security findings](SECURITY.md). Model B remains EXPERIMENTAL.

## DW-M016 working tree evidence

Base commit `68aa0e2f3e1c2967fad656a6c82c2a4ee2cf64e5` includes DW-M015.
No v1.5.0 tag was present on main or origin. The latest local tag was
v1.3.1. The historical release sections below retain their original scope.

### Retry and observability checks

The first suite run during Compose startup had one timeout at the local
webhook receiver's three-second wait. The unchanged receiver test passed
after teardown. The worker test also verified recovery on a second poll
after a simulated database error. Final `pytest -v` with Python 3.12.13,
pytest 9.0.3 and PostgreSQL 16.16 enabled produced the following summary.

```text
================= 193 passed, 1 warning in 204.71s (0:03:24) ==================
```

The warning is the existing Starlette TestClient HTTPX deprecation.

With a valid destination, `DRIFTWATCH_WEBHOOK_RETRY_WORKER=true` starts
one task per API process. The default is false. Set
`DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS` to an integer of at least 5
(default 15). Atomic claims limit concurrent sends. Consumers still need
idempotency after interrupted delivery. See the [quickstart](../README.md#optional-prometheus-and-grafana)
for the two runtime secrets and `--profile observability` commands.

```text
docker compose --profile observability config --quiet
exit 0
SUCCESS: /etc/prometheus/prometheus.yml is valid prometheus config file syntax
metrics HTTP 401
metrics HTTP 403
metrics HTTP 200
http://api:8000/metrics up
```

The HTTP probes used no key, the ingest key and the read key in order.
The Compose check used a temporary SQLite database and a local verification
image with the working backend mounted read-only. The image was built
before the test dependency refresh. This was a functional check, not a
certification of a final tagged image.

Grafana's initial disk-backed database migration exceeded the probe
window. A second isolated run used `GF_DATABASE_PATH=/dev/shm/dw16-grafana.db`
with the same provisioned dashboard and datasource. Grafana's authenticated
API returned the dashboard and its datasource proxy returned all five series.

```text
Grafana panels 5 ['driftwatch_active_alerts', 'driftwatch_latest_max_psi', 'driftwatch_monitor_runs_total', 'driftwatch_requests_total', 'driftwatch_webhook_deliveries_total']
```

At DW-M016, disk-backed startup and browser rendering were unverified.
DW-M017 covers those checks and a container restart above. Both DW-M016
Compose projects were removed.

### Security review

`bandit -r backend dashboard src -ll -f txt` (Bandit 1.9.4) scanned
2,696 lines with zero skipped files and no suppressions.

```text
Low: 0
Medium: 1
High: 0
B310  src/data/ingest.py:34  urlopen(URL, timeout=30)
```

The ingestion CLI uses a fixed HTTPS URL at archive.ics.uci.edu, with no
request parameter or configuration override. The new regression check pins
that constant. It does not enforce redirect policy or authenticate archive
content. Retain this finding for review before permitting configurable
downloads. The frozen source was left intact.

`pip-audit -r requirements.lock --no-deps --disable-pip --progress-spinner off`
(2.10.1) initially reported three rows, including PYSEC-2026-1845 twice.
Regenerating the hashed lock with pytest 9.0.3 and its Pygments dependency
removed both pytest rows. The rescan exited nonzero.

```text
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
------ ------- --------------- ------------
pillow 13.0.0  CVE-2026-137940
```

The [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
listed no patched release at review time. No direct ImageMath use appeared
in the three application directories. This does not rule out transitive
exposure. Keep untrusted images out of this pipeline, track a fixed release
and repeat the audit before public deployment. The Python audit excludes
container OS packages and Grafana plugins. `uv pip check` reported
`All installed packages are compatible` for 63 packages.

DW-M012 and DW-M013 are **APPROVED**. DW-M014 started from clean main
`8749b41a693632acd4a7e12f1b1c1d039ab39460`. The [draft release](GITHUB_RELEASE_v1.4.0.md)
retained the v1.3.1 runtime version until DW-M018. Published-tag
evidence below applies to the named builds only.

## 1. Repository integrity

**VERIFIED locally.** [DriftWatch](https://github.com/mahitss/DW-M0-Drift-Watch-)
DW-M012 verified the clean published tag [v1.3.1](https://github.com/mahitss/DW-M0-Drift-Watch-/tree/v1.3.1)
at `2d5de3bc09bfdbddd28b2972f7dc1935bcd4d05f`, matching main and the
remote tag target. The image and tests used that tree before the CI and
documentation edits. DW-M011 evidence at `642abbe` is historical.

## 2. Product completeness

**DW-M014 · VERIFIED locally.** The [Tesla T4 shadow report](MODEL_A_GPU_SHADOW_REPORT.md)
records a validation winner of LightGBM with test MAE 30.5489 versus frozen
30.7463 (−0.64%). The authenticated comparison endpoint returned HTTP 200
and Streamlit AppTest verified the MAE and R² charts. LightGBM stays offline.
The new charts have no fresh Chromium certification.

**VERIFIED locally.** The [PRD](PRD.md) monitoring workflow covers chronological
bike replay, feature drift, anomaly scoring, labeled performance, experimental
failure risk and persisted decisions. The CLI posted 12 labeled windows through
the authenticated API. All 12 returned DRIFT. The first normal window produced
INFO and the last recovery window produced WARNING. Scenario names describe
inputs. Recovery does not guarantee a cleared alert.

DW-M009 adds custom batch monitoring and Markdown and JSON incident reports.
Reports join immutable decisions and per-feature statistics to current alert
resolution. Historical counts absent from storage are marked N/A. Each upload
is independent. Its alert has no prior confirmation windows.

DW-M010 adds `POST /monitor/compare` using an uploaded reference. No bike
data, labels or models are needed. Pair records carry custom_pair and
UNAVAILABLE_CUSTOM_PAIR. These comparisons cannot establish model failure.

## 3. Architecture review

FastAPI owns persistence and calls the existing Python analysis modules.
The dashboard and CLI consume HTTP responses. The read-only
`GET /benchmarks/second-dataset` endpoint validates and caches the digits
adapter output once per application process. The UI compares the latest bike
run with a random split and four controls on 1,797 real handwritten digits.
The random split and missingness control returned NO_DRIFT, both feature shifts
returned DRIFT and the small batch returned INSUFFICIENT_EVIDENCE.
This verifies detector reuse. Neither bike model was evaluated on digits.

Custom CSVs use normalized UCI weather columns only. The existing drift
engine compares each observed column against the chronological training
partition. It requires 200 observations per sample. The anomaly engine fits
on the corresponding training columns and scores complete rows. A score
can exist even with insufficient drift evidence. Neither frozen prediction
model runs on uploads. Risk status is UNAVAILABLE_CUSTOM_BATCH.

For pairs, the service matches trimmed numeric headers case sensitively.
Text and mixed columns are excluded. Remove numeric IDs before upload.
Drift needs 200 observed values per feature per sample. Neutral internal
labels avoid UCI range rules. Only complete reference rows train Isolation
Forest. Without complete rows on both sides the anomaly rate is unavailable.

## 4. Security assessment

**VERIFIED locally.** DW-M007.1 (`7072615`) introduced optional X-API-Key
authentication. The benchmark rejects missing and incorrect keys when enabled.
Health and readiness probes remain public. Without DRIFTWATCH_API_KEY the
service is open. Keep it on loopback. Prefer environment credentials because
CLI arguments can appear in shell history. The three monitoring POST routes share 30 requests per
peer per rolling minute per process. Restarting resets the quota.
Raw CSVs, local SQLite, .env and both model binaries are ignored. SHA-256
checks before and after replay matched for both frozen models.

The API accepts one or two multipart files in memory. It limits the request to
5 MiB plus 8 KiB for framing per file and each CSV to 5 MiB. It validates .csv, CSV
media type, UTF-8, distinct allowlisted headers, row widths and numeric cells.
Blank cells count as missing. Nonfinite values and magnitudes above 1e30
are rejected. Out-of-range weather is counted. The database contains
aggregates, never the uploaded file, filename or row-level scores. Aggregates
can reveal information about small or homogeneous batches. Protect exports.

Pair uploads require exactly one reference_file and one current_file.
They reject bike leakage fields regardless of case and allow up to 512
columns per file. Feature names are retained and escaped in Markdown.

Webhook delivery defaults off. Only committed WARNING and CRITICAL decisions
trigger notification. The dispatcher checks every DNS answer, connects to a
validated IP and preserves the TLS hostname. HTTPS and public destinations
are required by default. The explicit local override permits HTTP and local
addresses. Keep it disabled in shared deployments. No redirects, environment
proxies or retries. Optional HMAC-SHA256 signs the exact JSON bytes. Failures
log a reason and run ID without URLs or credentials. The five-second deadline
includes DNS. A process holds up to 16 pending sends. Restarts and overload
can lose notifications. Enabled indicates configuration only.

## 5. Testing evidence

**DW-M014 · 174/174 standard tests passed.** Python 3.12.13, pytest 8.3.3.
The default `pytest -v` collected 175 items and reported
`174 passed, 1 skipped, 1 warning in 174.48s (0:02:54)`. The only skip
was the opt-in check below. Starlette warned about TestClient using HTTPX.

**DW-M014 · PostgreSQL 16.16 VERIFIED.** A disposable Docker container
served two separately started host Uvicorn processes. With
`DRIFTWATCH_PG_TEST_URL` set, `pytest -v tests/test_pg_concurrency.py`
reported **1 passed in 60.19s (0:01:00)**. Three waves of six requests
covered six empty-batch runs, six shifted CSV pairs and six history reads.
All 18 returned 200. Each read matched its snapshot count. Both workers
returned all 12 runs in descending ID order across pages of three, then
empty pages. All 12 distinct alerts mapped one-to-one to runs. The schema
and container were removed. This smoke test excludes simultaneous startup,
sustained throughput, inference load and distributed rate limiting.

**DW-M012 · exact v1.3.1 VERIFIED** with Python 3.12.13. Both commands
returned 0. The opt-in PostgreSQL test runs separately. Both warnings are
the existing Starlette TestClient deprecation, unrelated to Node.js.

```text
pytest -v
================== 149 passed, 1 warning in 83.38s (0:01:23) ==================
pytest -v tests/postgres_check.py
tests/postgres_check.py::test_postgres_restart PASSED                    [100%]
================== 1 passed, 1 warning in 126.78s (0:02:06) ===================
```

The [release CI run](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52475511670)
passed with a Node 20 annotation. The follow-up workflow pins checkout
v7.0.1 and setup-python v7.1.0 by commit. Both upstream action manifests
declare node24. A hosted run of the changed workflow remains unverified.

**DW-M011 VERIFIED locally** on Python 3.12.13. The opt-in live test runs
separately from the regression suite. Both commands returned exit code 0.

```text
pytest -v
======================= 149 passed, 1 warning in 56.95s =======================

pytest -v tests/postgres_check.py
tests/postgres_check.py::test_postgres_restart PASSED                    [100%]
================== 1 passed, 1 warning in 114.56s (0:01:54) ===================
```

Each invocation reported the same StarletteDeprecationWarning. Starlette
1.11.2 deprecates the TestClient integration with HTTPX 0.28.1 in favor
of httpx2. The warning remains visible. Migrating test clients needs
separate compatibility testing. No dependency or lock changes were made.

**DW-M010 VERIFIED locally.** All 116 previous cases and 33 new cases passed.

```text
================== 149 passed, 1 warning in 84.75s (0:01:24) ==================
```

Each concurrency test ran eight threads against one FastAPI TestClient and
a fresh file-backed SQLite database. Twelve empty-batch writes to one stream
and twelve paginated reads exercised transaction and quota handling.

| Limit per minute | Successful writes | HTTP 429 | Successful reads | HTTP 500 |
| ---: | ---: | ---: | ---: | ---: |
| 20 | 12 | 0 | 12 | 0 |
| 5 | 5 | 7 | 12 | 0 |

Page totals and rows matched one snapshot. Every accepted write had one
alert. This checks single-process behavior only. It does not establish
throughput under model inference, multiple workers or PostgreSQL contention.

The loopback test explicitly enabled local HTTP, verified the signature
on the received bytes and held the response open while monitoring returned.
Mocked transport checks covered selective delivery, DNS pinning, mixed
public/private answers, redirects, timeout and HTTP 500. External HTTPS
delivery was not exercised. Python compilation and Compose config passed.

**DW-M009 historical evidence.** Full `pytest -v` run with 97 existing and 19 new cases.
The warning concerns the Starlette TestClient httpx dependency.

```text
================== 116 passed, 1 warning in 86.76s (0:01:26) ==================
```

Python compilation and Compose configuration validation passed. Tests covered
the exact 5 MiB boundary, oversized and chunked requests, invalid MIME types,
leakage columns, malformed data, insufficient evidence, authorization and
shared throttling. An isolated SQLite dump contained neither the sentinel
cell nor filename. Exports included resolution and real labeled attributions.

## 6. UI/UX assessment

**DW-M012 · Playwright 1.62.0, Chromium 151.0.7922.34 VERIFIED.** The tagged
browser script ran against a separate empty PostgreSQL 16.16 Compose stack.
Both loopback HTTP probes returned 200. The browser authenticated with an
ephemeral key. A direct SQL query confirmed both persisted sources.

```text
Authenticated Chromium / 6 tabs / CSV run #1
Overview driftwatch-1.md PASS
Drift DRIFT Alert INFO
Alerts driftwatch-1.json PASS
CSV pair #2 / DRIFT / Wasserstein chart / anomaly summary PASS
1|custom_csv
2|custom_pair
```

**Previously verified with Streamlit AppTest in DW-M008.** All six tabs rendered without errors
or exceptions. Overview and Alerts each showed runs 1–12 in order with max
PSI, drift share, MAE, EXPERIMENTAL risk and INFO, WARNING and CRITICAL
markers. Generalization Benchmark showed all five controls. Timelines display
one page at a time and leave gaps for missing measurements. Each scenario
reconstructs its own history. A mixed replay is not one continuous incident.

**VERIFIED in headless Chromium 151 with Playwright.** The DW-M009 smoke
test authenticated against a live local API, found six tabs, submitted a
205-row synthetic weather CSV via Data Drift and observed DRIFT with INFO.
It downloaded and inspected Markdown from Overview and JSON from Alerts.
This is a functional check, with no claim of cross-browser or visual coverage.
To repeat, install Python Playwright and Chromium separately. With an empty
isolated stack on the default loopback ports and the same DRIFTWATCH_API_KEY
in the shell as the API, run `python scripts/browser_smoke.py`. The extended
DW-M010 check creates two runs. Against local Uvicorn and Streamlit it passed
the original downloads, submitted two 205-row latency CSVs, verified DRIFT,
selected Wasserstein and checked the chart, anomaly summary and unavailable
Model B label. It used temporary SQLite and an ephemeral key.

## 7. Infrastructure and packaging

**DW-M012 VERIFIED.** Docker 29.9.3 and Compose v5.7.0 validated the
postgres profile and built `driftwatch:1.3.1` with local image ID
`sha256:a0404db97c881645406dd14b566d5478c377f64d753d370f769e68cf15bf5027`.
API, dashboard and database were healthy. Package and OpenAPI versions
matched 1.3.1. The restart test verified the replay, webhook configuration,
CSV comparison, pagination, resolution and JSON report after restarts.
Both isolated projects were torn down with their volumes.

SQLite remains the default. Runs and alerts use newest-first SQL pagination
(default 50, maximum 200). **VERIFIED previously** during DW-M007.1, the
separate live PostgreSQL 16 test recovered persisted monitoring results and
alert resolution across restarts. See [hardening evidence](HARDENING_REPORT.md).
DW-M011 aligns project metadata and FastAPI to `1.3.1`. Both services use
`driftwatch:1.3.1`. CI checks all four values together. Version discovery
uses the OpenAPI document. The existing health response is unchanged.
See [DriftWatch CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/workflows/ci.yml)
for hosted results by commit.

**DW-M011 Docker Compose and PostgreSQL 16 VERIFIED.** Docker Engine
29.9.3 and Compose v5.7.0 passed `docker compose --profile postgres config --quiet`
and `docker compose build api`. The opt-in test used an isolated project,
temporary credentials and a fresh PostgreSQL volume. It checked the server
major version via the SQLAlchemy connection, then verified a labeled concept
replay, seven features, available risk and alert resolution across restarts.

The containerized API saw the same stored run. The installed distribution
and OpenAPI both returned 1.3.0. The dashboard returned HTTP 200. Missing
credentials returned 401 on run history. Health indicated disabled webhooks
on the host and enabled in the container without exposing the configured
test destination. This verifies configuration only.

The authenticated API compared two 205-row latency samples and returned
DRIFT with UNAVAILABLE_CUSTOM_PAIR. With a limit of one, offsets 0, 1 and 2
returned the pair, the replay and an empty page respectively, each with
total 2. The same pages, complete comparison report and resolved alert
survived PostgreSQL and API restarts. These were sequential checks. Concurrent
PostgreSQL load and browser interaction were outside this run. Compose
removed the test containers, network and volume.

**Docker Compose VERIFIED in DW-M009.** Docker Engine 29.9.3 and Compose v5.7.0 built
the earlier candidate image. The initial dashboard connection closed during startup.
Adding a Streamlit healthcheck at `/_stcore/health` made Compose wait for
both services. The clean rerun used `docker compose -p dw009 up -d --wait`,
an ephemeral API key and container-local SQLite. Playwright repeated the
full upload and download workflow on this stack. The final output included

```text
http://127.0.0.1:8000/health 200
http://127.0.0.1:8501 200
Authenticated Chromium / 6 tabs / CSV run #1
Overview driftwatch-1.md PASS
Drift DRIFT Alert INFO
Alerts driftwatch-1.json PASS
```

`docker compose -p dw009 down` removed both containers and their network.
The isolated project had no remaining running services.

## 8. Documentation inventory

Start with the [quickstart](../README.md) and [engineering ledger](ENGINEERING_LEDGER.md).
The [dataset](DATASET_REPORT.md), [Model A](MODEL_A_REPORT.md),
[drift engine](DRIFT_ENGINE_REPORT.md), [Model B](MODEL_B_REPORT.md),
[backend and dashboard](BACKEND_DASHBOARD_REPORT.md), [hardening](HARDENING_REPORT.md)
and [generalization](GENERALIZATION_REPORT.md) reports preserve milestone evidence.

## 9. Known limitations and accepted risks

**Model B remains EXPERIMENTAL.** DW-M007.2 selected thresholds on calibration
only under a 25% false-alarm ceiling. On 231 held-out pairs (49 positives),
none improved recall over its own 0.50 cutoff.

| Candidate | Selected cutoff | Recall | False-alarm rate |
| --- | ---: | ---: | ---: |
| Logistic regression | 0.570762 | 34.69% | 24.73% |
| Random forest | 0.575276 | 44.90% | 19.23% |
| Histogram boosting | 0.539682 | 42.86% | 26.92% |

Boosting exceeded the ceiling on evaluation. The 21 controlled episodes
reuse calendar windows. Independent production failures are still needed to
assess calibration and recall. Serving policy is unchanged. Rolling nowcasting
assumes recent labels and current weather are available. Shared keys and
process-local quotas are insufficient for public multi-tenant deployment.

## 10. Final verdict

**Level 3 — Local Research Complete.** DW-M031 verified the published
v1.8.0-rc1 build on local production Compose, including local TLS and
authenticated browser workflows. Published v1.7.1 passed the live
Compose, PostgreSQL, Prometheus and Grafana checks in DW-M027, including
fresh Viewer visits before and after restart.

Post-release [DW-M029 evidence](LOAD_AND_DR_REPORT.md) verifies synthetic
PostgreSQL recovery between two hosted VMs. The fixed-arrival live-batch
trial missed all four local SLOs at 4 RPS. Level 4 remains open pending
repeatable capacity evidence, production recovery objectives and isolation,
centralized identity management and public TLS. The drill exercised API
reads without serving models. It did not certify a full production failover.

The [DW-M030 controlled trials](LOAD_AND_DR_REPORT.md) sustained 8 mixed
RPS twice for 120 seconds using a separate generator process and an elevated
test-only ingest limit. At 20 RPS the serialized writer built a queue and
missed both POST latency budgets. The two processes shared one machine.
These post-release results leave Level 4 open.

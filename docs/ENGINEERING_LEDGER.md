# Engineering ledger | EOS v1.0

## DW-M001.1 | APPROVED (93c3bde)

- Origin is https://github.com/mahitss/DW-M0-Drift-Watch-.git
- Empty main baseline is 661da69a9316a29772d548a2d796e019adfb3676.
- Work branch is feat/dw-m001-1-foundation.
- Scope covers repository scaffolding, packaging, frozen configuration,
  pure validation functions, synthetic tests and the initial PRD.
- Real dataset ingestion and empirical evaluation remain outside this milestone.

## DW-M001.2 | APPROVED (8660407)

- Branch `feat/dw-m001-2-dataset` starts at 93c3bde.
- Acquired UCI 275 from the official ZIP. See the [dataset report](DATASET_REPORT.md)
  for the checksum, validated schema, missing hours and inclusive split boundaries.
- Freeze chronological 70/15/15 by observed rows. Round train and validation down
  separately and assign the remainder to test. Preserve missing hours as gaps.
- All 28 tests passed. No training or feature engineering performed.

## DW-M002 | APPROVED (094c339)

- Branch `feat/dw-m002-model-a` starts at 8660407.
- Compare weather and calendar inputs with exact historical demand offsets.
- Select by validation MAE and retain the training fit for one test evaluation.
- See [Model A report](MODEL_A_REPORT.md) for results and timing assumptions.

## DW-M003 | APPROVED (ea12e09)

- Created `feat/dw-m003-drift-engine` from merged main efa0168.
- Implemented batch BH correction, residual window comparisons, quality rules
  and a Train-only Isolation Forest. All 49 tests passed.
- See [controlled experiments](DRIFT_ENGINE_REPORT.md) for outcomes and limits.

## DW-M004 | APPROVED (a4576e4)

- Branch `feat/dw-m004-model-b-alerts` starts at merged main e478271.
- Added window monitoring, next-window risk, local explanations and stateful alerts.
- All 64 tests passed. Two runs reproduced identical metrics JSON.
- [Replay results](MODEL_B_REPORT.md) show persistent warnings on unmodified
  data. Independent failure logs and operational calibration remain outstanding.

## DW-M005 | APPROVED (0d724bd)

- Branch `feat/dw-m005-backend-dashboard` starts at merged main 0e054f2.
- Eight API operations, four SQLAlchemy tables and five Streamlit tabs.
- All 78 tests passed with the local models. The dashboard smoke test exercised
  a real replay and acknowledged its alert through a temporary SQLite database.
- See the [service guide](BACKEND_DASHBOARD_REPORT.md). Model B remains experimental.

## DW-M006 | Release certification

- Branch `feat/dw-m006-release-certification` starts at main 3c435b9.
- Packaging revision 3de4912 adds a hash-locked Python 3.12 stack, shared
  CPU image, Compose services and CI for main pushes and pull requests.
- Windows and Linux each passed 78 tests with artifacts. The image without
  artifacts passed 77 with the real replay skipped. Compose health, labeled
  inference and SQLite persistence across API restart passed locally.
- [EOS v1.0 release report](RELEASE_REPORT.md) assigns Level 3 to the
  v1.0.0 candidate. Model B remains EXPERIMENTAL. Hosted CI, browser E2E,
  PostgreSQL and production readiness remain unverified. No tag or publication.

## DW-M007.1 | APPROVED (7072615)

- Began at main 5ad1352 (v1.0.0) on `feat/dw-m007-1-hardening`.
- Added optional API keys, per-peer quotas, SQL pagination, structured request
  logs, readiness and an optional PostgreSQL 16 profile. No ML code changed.
- All 87 suite cases and a separate live PostgreSQL restart test passed.
  Authenticated dashboard AppTest also passed. See the
  [hardening report](HARDENING_REPORT.md) for scope and remaining limits.

## DW-M007.2 | Experimental operating points and detector generalization

**APPROVED** (`e62fc5d`)

- Branch `feat/dw-m007-2-generalization` starts at main 18529b8.
- Compared three classifiers on 231 held-out pairs after calibration-only
  cutoff selection. No classifier improved held-out recall. Model B remains
  EXPERIMENTAL and serving artifacts and policy remain unchanged.
- Ran both unchanged detector modules on 1,797 real handwritten digits.
  All 93 tests passed. See the [generalization report](GENERALIZATION_REPORT.md)
  for exact outcomes, shared-calendar limitations and reproduction commands.

## DW-M008 | Replay, timelines and generalization dashboard

**APPROVED** (`a844afb`, merged and tagged v1.1.0 at `e50d8d3`)

- Started at main `7304971` on `feat/dw-m008-v1-1-polish`.
- Added a labeled replay CLI, two paginated timelines and a sixth tab backed
  by a cached, read-only digits benchmark with the existing API key policy.
- All 97 tests passed. Model B remains EXPERIMENTAL. See the
  [release report](RELEASE_REPORT.md) for verification scope.

## DW-M009 | Custom CSV monitoring and incident reports

**APPROVED** (`e9f3530`, merged and tagged v1.2.0 at `9ff2d51`)

- Started from v1.1.0 on `feat/dw-m009-upload-reports-e2e`.
- Added bounded in-memory uploads, aggregate-only storage, Markdown and
  JSON exports, dashboard controls and a Playwright smoke test. Custom
  batches use UCI Train and bypass both frozen prediction models.
- See the [v1.2.0 candidate report](RELEASE_REPORT.md) for test and stack evidence.

## DW-M010 | Numeric CSV comparisons, webhooks and concurrency

**APPROVED** (`ea48576`, merged and tagged v1.3.0 at `b1ae6e0`)

- Started from main `9ff2d51` on `feat/dw-m010-pair-webhooks-concurrency`.
- Added independent reference/current comparisons, optional post-commit
  notifications and dashboard controls. Model B remains EXPERIMENTAL and
  unavailable for custom pairs.
- All 149 tests passed, including concurrent run creation, snapshot pagination
  and rate enforcement against file-backed SQLite. Headless Chromium and a
  signed loopback POST passed. See [release evidence](RELEASE_REPORT.md).

## DW-M011 | Release alignment and PostgreSQL certification

- Started at main `b1ae6e0` on `feat/dw-m011-v1-3-0-release`. The published
  v1.3.0 tag predates these changes and stays on the DW-M010 merge.
- Aligned package, FastAPI, both Compose services and CI checks to 1.3.0.
  Extended the opt-in live test to compare CSVs and verify paginated history
  and report recovery against the containerized API and PostgreSQL 16.
- All 149 regression tests and the separate PostgreSQL 16 test passed.
  The TestClient deprecation remains documented in the
  [release report](RELEASE_REPORT.md). No model or dependency changes.
- After local verification at `642abbe`, advanced the package, API, Compose
  images and version assertions to 1.3.1 for the patch release.

## DW-M012 | APPROVED | Published release verification and Colab

- Verified the exact DW-M011 merge and v1.3.1 tag at `2d5de3b`. All 149
  regression tests, the separate PostgreSQL restart test and PostgreSQL-backed
  Playwright smoke passed. See [release evidence](RELEASE_REPORT.md).
- Pinned both CI actions to Node 24 releases after the tagged run. Hosted
  confirmation of the revised workflow is pending.
- Verification merged at `e26b9ad`, followed by the Colab notebook at
  `df7ab95`. See the [Tesla T4 results](MODEL_A_GPU_SHADOW_REPORT.md).

## DW-M013 | APPROVED | Colab shadow comparison

- Merged at `8749b41`. The authenticated API and Streamlit AppTest verified
  the CUDA bundle and both charts. LightGBM recorded 33.3347 validation MAE,
  30.5489 test MAE and 0.9481 test R². The 0.64% reduction from frozen
  30.7463 does not justify an extra serving dependency. No promotion.

## DW-M014 | Local verification and v1.4.0 draft

- All 174 standard tests passed with one TestClient deprecation warning.
  The sole default skip passed separately against PostgreSQL.

- Branched from `8749b41`. Two Uvicorn processes against Docker PostgreSQL
  16.16 returned 18 concurrent HTTP 200 responses, 12 runs and 12 distinct
  alerts. See [test evidence](RELEASE_REPORT.md#5-testing-evidence).
- Prepared [release notes](GITHUB_RELEASE_v1.4.0.md). Model B remains
  **EXPERIMENTAL**. Version alignment and release approval remain open.

## DW-M015 | Metrics, durable webhook retries and scoped keys

- Started from clean main `d328a6d` after the DW-M014 merge. No v1.4.0 tag
  was present locally or on origin. Runtime versions and tags are unchanged.
- Added read/admin Prometheus text metrics, optional read and ingest keys,
  and admin-only delivery history and retry when authentication is enabled.
  See the [operator guide](../README.md#prometheus-scrape) for counter scope.
- Queue inserts share the run and alert transaction. A conditional database
  update reserves a send for 60 seconds. An operator or external scheduler
  must trigger retries. Delivery can repeat after a crash, so receivers must
  deduplicate run IDs. The original DNS checks, address pinning and HMAC
  transport apply to every attempt.
- With Docker PostgreSQL 16.16 and a simulated 503 then 200 receiver,
  a pending delivery survived application restart. Four concurrent admin
  retry calls claimed exactly one retry. The final state was DELIVERED and
  the attempt counter was two. This check used a local unauthenticated
  TestClient and did not send traffic to an external receiver.
- Full `pytest -v` with the PostgreSQL concurrency test enabled reported
  `187 passed, 1 warning in 263.39s (0:04:23)`. The existing Starlette
  TestClient HTTPX deprecation remains. Compose configuration validated.
- No changes to ML code or frozen artifacts. Model B stays **EXPERIMENTAL**.

## DW-M016 | APPROVED | Background retries, observability and audit

- Started on `feat/dw-m016-worker-observability-audit` from clean `68aa0e2`.
  The DW-M015 merge was present. No v1.5.0 tag existed. No release
  metadata or frozen models changed.
- Set `DRIFTWATCH_WEBHOOK_RETRY_WORKER=true` with a valid destination
  to enable one lifespan task per API process. The default is off.
  `DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS` defaults to 15, minimum 5.
  The task shares the manual retry method and database lease. Poll errors
  have fixed log codes. Shutdown wakes the task and awaits in-flight work.
- Added the [observability quickstart](../README.md#optional-prometheus-and-grafana).
  Compose config validation exited 0. Prometheus reported the authenticated
  metrics target UP. The unauthenticated, ingest and read probes returned
  401, 403 and 200 respectively.
- Grafana returned five panels and five series via its datasource proxy
  with an in-memory test database after disk-backed migration timed out.
  Final `pytest -v` with PostgreSQL 16.16 enabled reported
  `193 passed, 1 warning in 204.71s (0:03:24)`.
- Updated the release lock from pytest 8.3.3 to 9.0.3 with Pygments.
  Bandit found one medium B310 in the fixed UCI downloader and no high
  issues. pip-audit retained CVE-2026-137940 in Pillow 13.0.0 without a
  published fix. See the [audit details](RELEASE_REPORT.md#security-review).
- Merged at `4f882f4`. [GitHub Actions CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52568092116)
  passed in 51 seconds.

## DW-M017 | APPROVED | Grafana persistence, security triage and portfolio walkthrough

- Started from clean main `4f882f4` on `feat/dw-m017-grafana-security-showcase`.
  No v1.6.0 tag existed. The latest local tag remained v1.3.1.
- Added a Docker-managed Grafana data volume, SQLite write-ahead logging and
  a database health check with a 15-minute startup grace period. Grafana
  13.4.1 completed 732 primary migrations on first boot and skipped all
  732 on restart. Loading 49 plugins took over seven minutes on first boot.
- Added [security triage](SECURITY.md) and a [demo guide](ARCHITECTURE_AND_DEMO.md).
  Bandit reported one medium B310. pip-audit reported one unresolved Pillow
  advisory and no fixed version. No suppressions or lock changes.
- The saved user timezone and dashboard survived restart. The read-key
  scrape stayed UP. Playwright verified all five panels with zero errors
  on the initialized account. The [release report](RELEASE_REPORT.md#restart-and-rendering)
  records the first-visit history 404 and the separate catalog limitation.
  The temporary project and volume were removed.
- Final `pytest -v` with PostgreSQL 16.16 enabled reported
  `193 passed, 1 warning in 251.81s (0:04:11)`. Level 3 remains appropriate.
- Approved at `dbff9cb`, merged as `72a6f67`. [Merge CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52574365373) passed.

## DW-M018 | v1.6.0 release alignment

- Started on clean main at `72a6f67`. Aligned package, OpenAPI, Compose,
  CI and restart test versions and drafted [GitHub release notes](GITHUB_RELEASE_v1.6.0.md).
- PostgreSQL 16.16 enabled. Local `pytest -v` reported
  `193 passed, 1 warning in 120.58s (0:02:00)`. Observability Compose
  configuration validated. All three frozen artifact hashes matched.
- Gate the annotated v1.6.0 tag on a successful main CI run for the same
  SHA. Preserve the five earlier tags.
- **APPROVED** at `b76ca6d`. [CI passed](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52575923972)
  and the [v1.6.0 release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.6.0)
  was published.

## DW-M019 | Exact v1.6.0 release verification

- Built the detached release commit `b76ca6d4b8b188c277b43d326f691aa321707b8e`
  without source overrides. Both Compose application containers used the
  same image. The package and OpenAPI reported 1.6.0.
- Playwright Chromium checked six Streamlit tabs, both CSV workflows,
  Markdown and JSON downloads, and the pair comparison chart. PostgreSQL
  16.16 retained two runs and two distinct alerts across restart.
- Prometheus 3.17.0 scraped all five metrics. Grafana 13.4.1 retained
  its timezone preference and five panels. On the initialized account,
  the tagged browser test reported zero browser or datasource errors.
  The first-visit history 404 is recorded in the [release evidence](RELEASE_REPORT.md#dw-m019--published-v160-live-verification).
- Full tagged regression with PostgreSQL enabled reported
  `193 passed, 1 warning in 175.26s (0:02:55)`. Frozen artifact hashes
  matched. Removed the temporary project, credentials and checkout.
  Level 3 remains appropriate. No release tag or serving model changed.

## DW-M019 — APPROVED (ed185a1)

Merged in c6d09df. Published v1.6.0 verification accepted.

## DW-M020 — Local load, recovery and TLS blueprint

- [Load and recovery evidence](LOAD_AND_DR_REPORT.md) covers 1,366 successful
  requests at 11.282 RPS, 2,011.034 ms replay p95, PostgreSQL 16.16 restore
  parity across five tables and API restart. Standalone recovery also passed.
- [Deployment checklist](PRODUCTION_DEPLOYMENT.md) and Caddy 2.11.9 validation
  include a local TLS check. Public deployment and off-host recovery remain open.
- PostgreSQL-enabled `pytest -v` reported `195 passed, 1 warning in 96.78s (0:01:36)`.
  Existing Starlette TestClient deprecation remains. Frozen hashes matched.
  Level 3 retained.

## DW-M020 — APPROVED (74f9729)

Merged in f3c2836. GitHub Actions passed on main.

## DW-M021 — Frozen replay latency

- [Stage profile and load comparison](LOAD_AND_DR_REPORT.md#four-client-comparison)
  show replay p95 falling from 2011.034 to 1224.884 ms at four clients.
  Overall throughput was nearly flat and read latency increased. Live stream
  evaluation and all writes retain the original transaction path.
- Normalized PostgreSQL replay records matched across profiles. Backup,
  restore and API restart passed. No changes to src or serving artifacts.
- PostgreSQL-enabled regression reported `196 passed, 1 warning in 377.70s (0:06:17)`.
  The existing Starlette TestClient deprecation remains.

## DW-M021 — APPROVED (8686dcc)

Merged in fee80bb. GitHub Actions passed on main.

## DW-M022 — Live batches and read latency

- [Four PostgreSQL trials and read probe](LOAD_AND_DR_REPORT.md#dw-m022--live-batches-and-read-latency)
  measured a 28.40% drop in mean trial live POST p95 and 25.80% higher
  mean live-mix throughput. All four normalized live digests matched.
- Reused category counts, native pool discovery, timestamps and the
  partial-batch reference. No change to frozen artifacts or read handlers.
  Historical read tails did not reproduce. Live-mix health p95 increased.
- PostgreSQL-enabled regression reported `200 passed, 1 warning in 72.84s (0:01:12)`.
  Existing Starlette TestClient deprecation remains.

## DW-M022 — APPROVED (43f801f)

Merged in cf83cff. GitHub Actions passed on main.

## DW-M023 — Fixed-rate health probe and v1.7.0 release preparation

- [Health isolation](LOAD_AND_DR_REPORT.md#dw-m023--fixed-arrival-health-isolation)
  showed no DB checkouts from health or worker saturation. The 1 ms switch
  control had inconsistent tails. Retained existing liveness behavior.
- Aligned package, OpenAPI, Compose, CI, restart checks and documentation.
  Prepared [release notes](GITHUB_RELEASE_v1.7.0.md). No publication or tag.
- Observability Compose configuration passed. PostgreSQL-enabled regression
  reported `200 passed, 1 warning in 150.60s (0:02:30)`. The Starlette
  TestClient deprecation remains.

## DW-M023 — APPROVED (cdf9d52)

Merged in 3d763f9. CI passed and v1.7.0 was tagged and published.

## DW-M024 — Published v1.7.0 verification

- [Release evidence](RELEASE_REPORT.md#dw-m024--published-v170-live-verification)
  records the detached tag build, PostgreSQL 16.16 persistence, authenticated
  Prometheus 3.17.0 scrape and Grafana 13.4.1 restart checks.
- Chromium passed the Streamlit upload, exports and pair comparison. All
  five Grafana panels passed before and after controlled restart with
  initialized history. Fresh-account history 404 and list-page quota 501
  responses remain documented limitations.
- Tagged regression rerun with PostgreSQL enabled reported
  `200 passed, 1 warning in 160.30s (0:02:40)`. The report records the
  earlier environment error and worker timeout. Frozen hashes matched.
  Level 3 retained. No serving code, release or tag changes.

## DW-M024 — APPROVED (b42ada1)

Merged in ae0452f. CI passed on main.

## DW-M025 — Grafana first visit

- [Release evidence](RELEASE_REPORT.md#dw-m025--grafana-first-visit)
  records the original history 404 and quota 501, native unified storage
  configuration and per-account history initialization. Existing history
  survived container recreation unchanged.
- Chromium on a new volume passed five panels and both quota queries
  with zero browser errors for a new Viewer with team membership and the
  default admin. Temporary users, team, credentials and stack removed.
- A loopback webhook timeout cleared on a full PostgreSQL-enabled rerun
  (`201 passed, 1 warning in 235.97s (0:03:55)`). No release tag changed.

## DW-M025 — APPROVED (b195088)

Merged in 3dd1361. [DriftWatch CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52804707856)
passed on the merge commit.

## DW-M026 — v1.7.1 patch

- Aligned version metadata and prepared [Grafana patch notes](GITHUB_RELEASE_v1.7.1.md).
  The earlier first-visit evidence remains scoped to DW-M025.
- Observability Compose validation passed. PostgreSQL 16.16 regression
  reported `201 passed, 1 warning in 192.69s (0:03:12)`. Frozen model
  and shadow ZIP checksums matched. No serving logic changed.

**DW-M026 APPROVED** at `11a4142` (published v1.7.1).

## DW-M027 — Published v1.7.1 verification

- Built the exact tag in a detached checkout. PostgreSQL 16.16 retained
  both runs and alerts after restart. Prometheus 3.17.0 scraped all five metrics.
- Chromium passed both CSV workflows and all five Grafana 13.4.1 panels
  as admin and as separate fresh Viewers before and after restart.
  History and quota checks returned 200. No browser or datasource errors.
- Tagged regression suite reported `201 passed, 1 warning in 178.67s (0:02:58)`.
  Frozen hashes matched and the isolated stack was removed.
  See the [release evidence](RELEASE_REPORT.md) for scope and limitations.

**DW-M027 APPROVED** at merge `ca9ae64`. [CI passed](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52914229049).

## DW-M028 — Local SLO gate, recovery drill and dependency review

- On 2026-12-31 the fixed-arrival replay completed 480/480 requests at
  4 RPS. All four routes passed the proposed local latency and error budgets.
- PostgreSQL 16.16 recovered all five tables and both sequences after
  checksum verification and simulated host rotation. See the
  [load and recovery evidence](LOAD_AND_DR_REPORT.md).
- [Security recheck](SECURITY.md) retained B310 and the unpatched Pillow
  advisory. No suppressions or dependency changes.
- PostgreSQL-enabled regression reported `205 passed, 1 warning in 134.18s (0:02:14)`.
  The existing Starlette TestClient warning remains. Level 3 stands pending
  independent off-host recovery and production load evidence.

**DW-M028 APPROVED** at merge `8999e3c` ([CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52928800645)).

## DW-M029 — Fixed arrivals on real data and independent recovery

- Added `--live` for scheduled labeled UCI batches and a database persistence
  check. At 4 RPS the client reported 305 HTTP 200 responses out of 480.
  All four local gates failed. See the [trial results](LOAD_AND_DR_REPORT.md).
- [Two hosted runner jobs](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52929642676)
  verified a synthetic PostgreSQL 16.16 dump across distinct VMs at
  `6238c76`, including full table hashes, sequences and API reads.
- PostgreSQL-enabled regression reported `209 passed, 1 warning in 546.43s (0:09:06)`.
  The existing Starlette TestClient deprecation remains. Model A, Model B
  and shadow ZIP hashes matched the starting checkout. Level 4 remains open.

**DW-M029 APPROVED** at `2facd58` ([CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/52992528476)).

## DW-M030 — Generator isolation and live write throughput

- Seven fresh PostgreSQL 16.16 trials returned 4,160 HTTP 200 responses.
  Both generator modes passed at 4 RPS. Two isolated 120-second trials
  sustained 8 mixed RPS with complete persistence and all SLOs passing.
- At 20 RPS writer wait reached 3993.062 ms p95 and POST missed its
  latency gates. See [measurements and limits](LOAD_AND_DR_REPORT.md)
  and [per-trial results](DW_M030_RESULTS.json).
- PostgreSQL-enabled regression reported `216 passed, 1 warning in 81.31s (0:01:21)`.
  The existing Starlette TestClient deprecation remains. No serving code
  or frozen models changed. Keep Level 3 pending production evidence.

## DW-M029 — Production Compose and staging (v1.8.0-rc1 preparation)

This assignment reuses the earlier recovery mission number. DW-M028
remains APPROVED at `8999e3c`. Staging work started from `78c637e`.

- Added the [production override](../docker-compose.prod.yml) and
  [staging checklist](STAGING_CHECKLIST.md). Only Caddy publishes ports.
  PostgreSQL 16.16 is mandatory, the API retry worker is enabled and
  observability remains optional. Admin, read, ingest and signing secrets
  are required by the override.
- Compose v5.7.0 config validation exited 0 with and without observability.
  Local CI topology assertions passed. Missing admin key exited 1.
  Caddy reported `Valid configuration`. Five Bash blocks passed syntax checks.
- PostgreSQL-enabled regression reported `216 passed, 1 warning in 419.53s (0:06:59)`.
  The existing Starlette TestClient warning remains. Frozen SHA-256 values
  and historical tag references matched. No package or tag changes.
- Public issuance, a full staging deployment, scheduled off-host transfers
  and hosted CI remain unverified for this branch. Review the bootstrap
  database role and complete the go-live checks before public exposure.

**DW-M029 production Compose APPROVED** at `00ed73a`
([successful CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/53004753514)).

## DW-M030 — v1.8.0-rc1 release candidate

- Aligned source, OpenAPI, both Compose files, staging instructions and
  CI. Verified the installed Python distribution as `1.8.0rc1`.
- Base observability, production and production with observability all
  passed Compose validation. PostgreSQL 16.16 regression reported
  `216 passed, 1 warning in 181.28s (0:03:01)`. The existing Starlette
  TestClient warning remains.
- Prepared [pre-release notes](GITHUB_RELEASE_v1.8.0-rc1.md). Public TLS,
  production recovery and capacity checks remain staging gates. Level 3
  remains unchanged. The annotated tag requires successful CI on main.

**DW-M030 release candidate APPROVED** at `b531a1b`
([CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/53006064389),
[published pre-release](https://github.com/mahitss/DW-M0-Drift-Watch-/releases/tag/v1.8.0-rc1)).

## DW-M031 — v1.8.0-rc1 live production Compose verification

- Built from the detached tag. Caddy 2.11.9 served verified local TLS 1.3
  at `dw.localhost`. Scoped access, redirects, HSTS and private route
  exclusions passed. The [release report](RELEASE_REPORT.md) records the
  loopback override, test relay and hostname constraints.
- PostgreSQL 16.16 retained two runs and alerts. Prometheus 3.17.0 scraped
  five metrics. Chromium passed both Streamlit CSV workflows and all five
  Grafana 13.4.1 panels for admin and fresh Viewers. A full stack restart
  preserved the CA and database state. Public ACME remains unverified.
- Tagged regression reported `216 passed, 1 warning in 153.25s (0:02:33)`.
  Frozen hashes matched. Temporary deployment resources were removed.

**DW-M031 APPROVED** at `399ac24` ([CI](https://github.com/mahitss/DW-M0-Drift-Watch-/actions/runs/53009471655)).

## DW-M032 — Public-path and signed retry checks (partial)

- Temporary public DNS and TLS 1.3 reached a health-only probe. Caddy
  2.11.9 issued a local origin certificate. The public edge used Google
  Trust Services. Dedicated staging DNS and public Caddy ACME issuance
  remain open. See the [release evidence](RELEASE_REPORT.md).
- A disposable HTTPS receiver rejected a bad signature (403), validated
  two matching HMAC-signed CRITICAL deliveries and returned 503 then 204.
  The PostgreSQL-backed worker retried after 45.641 seconds. The queue
  ended DELIVERED and manual retry processed zero.
- Both tunnels closed and the disposable databases, Compose volumes and
  networks were removed. Frozen Model A, Model B and Colab ZIP SHA-256
  values matched. Only documentation changed. Level 3 remains in effect.

## DW-M033 | Staging ACME rehearsal — PARTIAL

- DW-M032 evidence merge approved at d0ea9e1. Public staging remains open.
- Verified local Caddy issuance and automatic renewal against Pebble.
  See [leaf evidence](RELEASE_REPORT.md) and [deployment gates](STAGING_CHECKLIST.md).
- No public VM or hostname provisioned. Public issuance and renewal require
  provider access and independent verification. Level 3 retained.
- Frozen Model A, Model B and Colab ZIP SHA-256 hashes matched before and after.

## DW-M034 | Google Cloud IPv6 staging — PARTIAL

- DW-M033 evidence approved at 1018d26. Switched staging to a direct IP
  certificate probe. No DNS changes or paid services enabled.
- Local Pebble IPv6 issuance and renewal passed. Public verification
  awaits Google Cloud trial activation. See [results](RELEASE_REPORT.md).

## DW-M035 | IPv6 API rehearsal — PARTIAL

- DW-M034 merged at 0d7ea7f. No usable Google Cloud trial found on recheck.
- Verified local FastAPI health across Pebble renewal with --ipv6 --api.
  [Evidence](RELEASE_REPORT.md). No external deployment or public CA validation.

## DW-M037 | Dashboard, replay performance and demo

- Local branch from 786def9. Deployment remains paused.
- Added on-demand tabs, decision guidance, responsive summaries, a
  dashboard preview and a CSV-to-incident walkthrough.
- [Replay measurements](LOAD_AND_DR_REPORT.md#dw-m037-local-replay-check)
  cover five labeled scenarios. Model A and B hashes matched before and after.
- Local pytest with temporary PostgreSQL — 217 passed, 1 warning in 69.71s.
  The existing Starlette TestClient deprecation remains.
- Headless Chromium on loopback with disposable SQLite passed authenticated
  CSV upload, both exports, paired comparison, all six tabs and 12 replay
  requests. Inspected the overview at 1440 and 390 pixels. Used the local
  Chromium executable override for the Playwright smoke run.

## DW-M038 | Model B shadow evaluation

- DW-M037 merged at 785ae8a. Deployment remains paused.
- [Offline study](MODEL_B_SHADOW_STUDY.md) used disjoint fit, sigmoid,
  selection and evaluation windows. Locked logistic candidate recall
  rose from 35.37% to 58.54% against frozen B on 627 controlled pairs.
  Brier fell from 0.193446 to 0.116418. Gradual failures remain undetected.
- EXPERIMENTAL only. Both serving hashes matched before and after the run.
  No change to thresholds, API or alerts. Local PostgreSQL-backed suite
  completed with 222 passed and one existing TestClient warning.

## DW-M039 | Model B replay dashboard

- DW-M038 merged at ea25e6e. Replayed the locked study and packaged aggregate
  scores, scenario counts and reliability bins for the Failure Risk tab.
- Across 627 pairs, the shadow model caught 96 of 164 failures versus 58
  for frozen B. ECE5 fell from 0.173430 to 0.071977. Both missed all eight
  gradual failures. Deployment remains paused and both model hashes match.
- Streamlit AppTest covered empty history. Local pytest recorded 223 passed,
  one opt-in PostgreSQL skip and one warning. No serving or alert changes.

## DW-M040 | Temporal Model B and early warning

- DW-M039 merged at 0af2ad8. [Chronological study](MODEL_B_TEMPORAL_STUDY.md)
  separated shift detection from failure prediction. The weather signal
  found 6/8 original shifts. All eight failure targets also failed in control.
- Reject temporal logistic regression (35/164 versus matched 81/164)
  and the hourly error watch (83/83 false windows). No promotion.
- Local regression passed 227 tests with one skip and one existing warning.
  Both serving hashes unchanged. Deployment paused.

## DW-M041 | Interactive drift playground

- DW-M040 merged at ffa3219. Added an in-memory numeric CSV and synthetic
  demo playground with signed shifts, seeded spikes, time-order and
  distribution plots, KS and PSI diagnostics and a reset action.
- Streamlit widget tests confirmed read-only API traffic. Headless Chromium
  with a loopback mock API verified both plots, a 300-row CSV, sudden shift
  selection and reset without page exceptions. Full Compose smoke not run.
- 230 passed, 1 skipped, 1 warning in 73.71s. Deployment paused and
  frozen Model A/B hashes unchanged.

## DW-M042 | Incident analysis in Alerts

- DW-M041 merged at 4003b4b. Reused the selected JSON report to explain
  recorded reasons, rank flagged shifts by JS and show signed Model B
  effects separately. Recommendations are read-only investigation guidance.
- Streamlit AppTest verified historical selection and no write requests.
  A local webhook test timed out once. The unchanged full rerun recorded
  239 passed, 1 skipped, 1 warning in 248.73s. Deployment remains paused.

## DW-M043 | Independent dataset and regression-model monitoring

- DW-M042 merged at 8107dbf. Added named prediction streams, scoped ingestion,
  reference checksum pinning, filtered history and independent alert streaks.
  Raw reference files must be supplied again. No model loading or promotion.
- Streams compares predictions, drift and labeled MAE/RMSE, warning on
  mismatched latest evaluation rows. Read the README for CSV requirements.
- SQLite restart and concurrent registration, scope enforcement, partial
  labels and Streamlit comparison tests passed. Full suite recorded
  245 passed, 1 skipped, 1 warning in 136.93s. Live PostgreSQL and full
  browser stack unverified. Frozen hashes unchanged. Deployment paused.

## DW-M044 | Live monitoring

- DW-M043 merged at c8c1b26. Live polls one read-only snapshot every
  10 seconds by default. Pin five sources or follow recent activity.
  Each source has an independent history budget and current resolution state.
- SQLite and Streamlit tests covered per-source depth, auth, resolution
  changes and pinning. Headless Chromium with a loopback mock API verified
  automatic polling, pause, manual refresh and tab exit. The full Compose
  smoke and live PostgreSQL were not run.
- 249 passed, 1 skipped, 1 warning in 106.57s. Deployment remains paused.
  Frozen serving hashes unchanged.

## DW-M045 | PDF incident reports

- DW-M044 merged at 70b5d61. Overview and Alerts now generate an A4 PDF
  on download. The API reads stored evidence and up to ten same-source
  decisions through the chosen run. Current resolution times are included.
- Rendered a synthetic report with Poppler and inspected the page. Verified
  pagination, escaped identifiers, ranking, access scopes and missing scores.
  Authenticated Chromium downloads passed in both tabs on loopback with
  temporary SQLite. Full suite recorded 252 passed, 1 skipped, 1 warning
  in 96.54s. PostgreSQL and Docker were not exercised.
- Deployment paused. Frozen serving hashes unchanged.

## DW-M046 | Guided dashboard demo

- DW-M045 merged at b00a361. Added a four-window synthetic walkthrough,
  responsive navigation, a shared theme and an empty-state demo entry.
  The tour uses the real drift, anomaly and alert logic with a local PDF.
- Headless Chromium tested all stages with an unreachable API, verified the
  download, reset, exit and sidebar re-entry, and checked a 390 px viewport.
  [Presentation notes](ARCHITECTURE_AND_DEMO.md#90-second-guided-demo).
- 254 passed, 1 skipped, 1 warning in 157.39s. No live PostgreSQL or Docker
  verification. Frozen hashes unchanged and deployment paused.

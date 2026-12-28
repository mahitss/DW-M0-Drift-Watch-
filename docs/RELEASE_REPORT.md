# DriftWatch v1.0.0 | EOS v1.0 Engineering Release Report

**Level 3 — Release Candidate / Local Research Complete**

Model B is **EXPERIMENTAL**. This audit covers local research and demonstration.
Publication, production use and automated incident response are outside this verdict.

## 1. Repository integrity

**VERIFIED** · [GitHub repository](https://github.com/mahitss/DW-M0-Drift-Watch-).
The working tree was clean on main at the start. The local and remote main
and DW-M005 refs agreed. The release branch was created from that merge.

| Branch | Audited revision |
| --- | --- |
| main | `3c435b996f152c27f1a01dd85645f3e7926e7fda` |
| feat/dw-m005-backend-dashboard | `0d724bd5811b2a1fb0149fcb50aa2ac5d7d08894` |
| feat/dw-m006-release-certification | `3de49120b5b43417d7ea9271aeb25c5683cf49b9` (tested packaging commit, clean tree before report) |

The package version is 1.0.0. No merge, push or release tag is part of this audit.
Use `git status --short --branch` to check the current checkout.

## 2. Product completeness

**VERIFIED locally** · The UCI hourly pipeline checks schema, data quality,
calendar gaps and chronological separation. The frozen 12,165 / 2,606 / 2,608
split feeds the rolling Model A evaluation and controlled monitoring replays.
The API exposes feature shifts, prediction summaries, observed window MAE,
experimental risk, local effects and alert history. SQLite tests cover restart
persistence and manual resolution.

**PARTIALLY VERIFIED** · The PRD questions about hour-specific degradation and
changes in conditional demand still require targeted outcome analysis. A shift in
inputs or predictions alone cannot establish concept drift. No production
failure stream or automated retraining policy has been validated.

## 3. Architecture review

**VERIFIED by inspection** · Data, features, models, monitoring, drift, anomaly,
risk, explanation and alert decisions live under `src/`. FastAPI validates
requests and orchestrates those modules. SQLAlchemy stores decisions, feature
results and registry metadata. Streamlit consumes HTTP responses. No estimator
or statistical test implementation was duplicated for packaging. The release
changes leave modeling code and thresholds unchanged.

## 4. Security assessment

**VERIFIED within scan scope** · Tracked-file inspection and credential-pattern
checks identified no secrets, raw CSVs, databases or serialized models. No staged
file exceeded 1 MiB. Ignore rules cover local environments, raw data, artifacts,
SQLite files and sidecars. The image copies only selected project paths and runs
as UID 1000. Both host ports bind to loopback. CI grants read-only repository
contents and does not persist checkout credentials.

**UNVERIFIED** · No comprehensive secret, dependency vulnerability or penetration
audit was performed. Pydantic validates request contracts. The service lacks
authentication and TLS. Keep it on a trusted host. Joblib loading can execute
code, so mount only trusted artifacts. Do not commit DATABASE_URL credentials.

## 5. Testing evidence

**VERIFIED** · Windows CPython 3.12.13, pytest 8.3.3, isolated project environment
with the original CSV and both local models. Package installation succeeded
with build isolation disabled after hash-checked dependency installation.
`uv pip check` found all 60 installed distributions compatible.

| Suite | Passed |
| --- | ---: |
| test_alerts.py | 9 |
| test_anomaly.py | 5 |
| test_backend.py | 14 |
| test_drift.py | 7 |
| test_features.py | 9 |
| test_model_b.py | 5 |
| test_monitoring.py | 1 |
| test_split.py | 13 |
| test_validate.py | 15 |
| **Total** | **78** |

```text
pytest -v
================== 78 passed, 1 warning in 326.24s (0:05:26) ==================
```

Starlette warned about future HTTPX TestClient compatibility. No failures or
skips occurred. The dashboard and four backend entry modules compiled with
`python -m py_compile dashboard/app.py backend/app.py backend/db.py backend/schemas.py backend/service.py`.
Python safe_load parsed configs/config.yaml and tomllib read package version 1.0.0.

## 6. UI/UX assessment

**VERIFIED in DW-M005 AppTest** · Overview, Data Drift, Performance & Model A,
Failure Risk (Experimental) and Alerts rendered against a loopback API.
The concept replay produced two Plotly charts, 14 signed effects and a persisted
acknowledgement. The risk view carries a prominent EXPERIMENTAL warning.
**UNVERIFIED** · AppTest does not establish browser layout, accessibility,
responsive behavior or complete browser-driven E2E coverage.

## 7. Infrastructure and packaging

**VERIFIED** · Python 3.12.13 in an isolated Windows environment. The uv-generated
universal `requirements.lock` fixes versions and distribution hashes for core,
app and test dependencies. It excludes unused optional ML and monitoring extras.
Install with the README commands. To deliberately refresh the lock, review
`release.in` and use the compile command in the lock header with uv 0.12.15.
Review dependency changes and rerun the suite before accepting a refresh.
The base image uses a Python patch tag. A byte-identical build is not guaranteed.

**VERIFIED locally** · Docker Desktop Linux engine and CLI 29.9.3, Compose 5.7.0.
The daemon initially required startup. `docker compose config --quiet` exited 0.
`docker compose build api` built the shared CPU image driftwatch:1.0.0 from
python:3.12.13-slim, with resolved base digest
`sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36`.
Image pip check reported no broken requirements.

Network-disabled container tests with the tests directory mounted read-only:

```text
Without local artifacts: 77 passed, 1 skipped, 1 warning in 33.94s
With read-only data and artifacts: 78 passed, 1 warning in 25.02s
```

Only test_real_labeled_replay skipped in the first run. Both runs reported
the same Starlette deprecation. The Compose smoke test used an isolated project
and a separate SQLite filename on the host bind mount. The API health probe
checks HTTP liveness. Artifact presence and actual inference were checked separately.

```text
GET /health
{"status":"ok","model_a":true,"model_b":true,"dataset":true}
GET /_stcore/health (dashboard)
ok
POST /monitor/run (concept window 5, labeled)
run=1 decision=CRITICAL risk=0.790176832173258
SQLite restart verified run=1
```

The test containers and temporary database were removed. SQLite defaults to
`artifacts/driftwatch.db`. A PostgreSQL override requires DATABASE_URL and
an installed driver. The live test used existing artifacts. Regeneration
inside containers from an empty host directory remains **UNVERIFIED**.

**PARTIALLY VERIFIED** · Python safe_load parsed the workflow and Compose files.
CI targets pushes and pull requests to main, installs locked packages, checks
dependency compatibility, validates configuration, compiles the UI and backend
and runs pytest. **UNVERIFIED** · No hosted GitHub Actions run was triggered.
Clean CI checkouts lack local artifacts and skip the real replay integration
case. PostgreSQL, migrations and cross-worker synchronization remain unverified.

## 8. Documentation inventory

| Document | Purpose |
| --- | --- |
| [PRD](PRD.md) | Scope and five monitoring questions |
| [Dataset](DATASET_REPORT.md) | Provenance, missing hours and boundaries |
| [Model A](MODEL_A_REPORT.md) | Rolling evaluation and inputs |
| [Drift engine](DRIFT_ENGINE_REPORT.md) | Tests, FDR and anomaly controls |
| [Model B](MODEL_B_REPORT.md) | Controlled scenarios, calibration and limits |
| [Backend and dashboard](BACKEND_DASHBOARD_REPORT.md) | Eight endpoints, storage and UI |
| [Engineering ledger](ENGINEERING_LEDGER.md) | Milestones and approval history |

## 9. Known limitations and accepted risks

Accepted only for local research. Model A assumes same-hour weather and timely
prior actuals. The 165 missing hours require exact lag lookup. Model B's logistic
classifier caught 7 of 17 failures (41.18% recall) and raised 4 false alarms in
38 negative pairs. Calibration used just 15 correlated replay pairs. The
combined policy continued warning on unmodified data. Require independent
failure logs and threshold review before allowing real notifications.
The unauthenticated single-worker API, unbounded histories and local storage
have not been certified for shared deployment.

## 10. Final verdict

**Level 3 — Release Candidate / Local Research Complete.** The evidence supports
a reproducible local demonstration with explicit experimental labeling. Higher
assurance requires a hosted CI result, browser E2E evidence, security hardening,
and operational validation of alert burden and calibration. No production
approval or public release is implied.

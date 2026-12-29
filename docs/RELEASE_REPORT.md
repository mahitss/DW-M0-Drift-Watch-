# DriftWatch v1.1.0 | EOS v1.0 Engineering Release Report

## 1. Repository integrity

**VERIFIED locally.** [DriftWatch](https://github.com/mahitss/DW-M0-Drift-Watch-)
branch `feat/dw-m008-v1-1-polish` started from clean main
`73049711fa6b68ffc0d9806774c0c779289c2c77` after DW-M007.2 (`e62fc5d`).
This report travels with the candidate commit. No v1.1.0 tag has been issued.

## 2. Product completeness

**VERIFIED locally.** The [PRD](PRD.md) monitoring workflow covers chronological
bike replay, feature drift, anomaly scoring, labeled performance, experimental
failure risk and persisted decisions. The CLI posted 12 labeled windows through
the authenticated API. All 12 returned DRIFT. The first normal window produced
INFO and the last recovery window produced WARNING. Scenario names describe
inputs. Recovery does not guarantee a cleared alert.

## 3. Architecture review

FastAPI owns persistence and calls the existing Python analysis modules.
The dashboard and CLI consume HTTP responses. The read-only
`GET /benchmarks/second-dataset` endpoint validates and caches the digits
adapter output once per application process. The UI compares the latest bike
run with a random split and four controls on 1,797 real handwritten digits.
The random split and missingness control returned NO_DRIFT, both feature shifts
returned DRIFT and the small batch returned INSUFFICIENT_EVIDENCE.
This verifies detector reuse. Neither bike model was evaluated on digits.

## 4. Security assessment

**VERIFIED locally.** DW-M007.1 (`7072615`) introduced optional X-API-Key
authentication. The benchmark rejects missing and incorrect keys when enabled.
Health and readiness probes remain public. Without DRIFTWATCH_API_KEY the
service is open. Keep it on loopback. Prefer environment credentials because
CLI arguments can appear in shell history. Replay defaults to 30 requests per
peer per rolling minute per process. Restarting resets the quota.
Raw CSVs, local SQLite, .env and both model binaries are ignored. SHA-256
checks before and after replay matched for both frozen models.

## 5. Testing evidence

**VERIFIED locally.** Full `pytest -v` run with 93 existing and four new tests
in the suite. The warning concerns the Starlette TestClient httpx dependency.

```text
================== 97 passed, 1 warning in 63.36s (0:01:03) ===================
```

Compilation passed for the API, response schemas, dashboard, CLI and new tests.
The separate live test used Uvicorn, temporary SQLite and an ephemeral API
key. The CLI output was checked for key disclosure.

## 6. UI/UX assessment

**VERIFIED with Streamlit AppTest.** All six tabs rendered without errors
or exceptions. Overview and Alerts each showed runs 1–12 in order with max
PSI, drift share, MAE, EXPERIMENTAL risk and INFO, WARNING and CRITICAL
markers. Generalization Benchmark showed all five controls. Timelines display
one page at a time and leave gaps for missing measurements. Each scenario
reconstructs its own history. A mixed replay is not one continuous incident.
Browser layout and interaction testing remain **UNVERIFIED**.

## 7. Infrastructure and packaging

SQLite remains the default. Runs and alerts use newest-first SQL pagination
(default 50, maximum 200). **VERIFIED previously** during DW-M007.1, the
separate live PostgreSQL 16 test recovered persisted monitoring results and
alert resolution across restarts. See [hardening evidence](HARDENING_REPORT.md).
For this candidate the CI, Compose and configuration YAML parsed and package
metadata reported 1.1.0. A fresh container build, PostgreSQL rerun and hosted
GitHub Actions for this commit are **UNVERIFIED**.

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

**Level 3 — Release Candidate / Local Research Complete.** Ready for merge
review. Require a green hosted run on the merged SHA before tagging v1.1.0.
Repeat the container and browser smoke checks before distributing the image.

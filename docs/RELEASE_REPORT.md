# DriftWatch v1.3.0 readiness | EOS v1.0 Engineering Release Report

## 1. Repository integrity

**VERIFIED locally.** [DriftWatch](https://github.com/mahitss/DW-M0-Drift-Watch-)
branch `feat/dw-m010-pair-webhooks-concurrency` started from clean main
`9ff2d51ce110a622d36446ba135b685e99ec5bbe` (v1.2.0). That merge passed
hosted CI. This candidate is local and untagged.

## 2. Product completeness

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

SQLite remains the default. Runs and alerts use newest-first SQL pagination
(default 50, maximum 200). **VERIFIED previously** during DW-M007.1, the
separate live PostgreSQL 16 test recovered persisted monitoring results and
alert resolution across restarts. See [hardening evidence](HARDENING_REPORT.md).
The inherited package/API version is 1.2.0rc1 and Compose uses 1.2.0-rc.
Align these and the CI version assertion before tagging. Docker execution,
PostgreSQL and hosted Actions for DW-M010 are **UNVERIFIED**.

**Docker Compose VERIFIED in DW-M009.** Docker Engine 29.9.3 and Compose v5.7.0 built
`driftwatch:1.2.0-rc`. The initial dashboard connection closed during startup.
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

**Level 3 — Release Candidate / Local Research Complete.** Review the upload
contract and require green hosted CI on the merged SHA before tagging v1.3.0.
Public deployment remains outside this certification. Load testing, browser
coverage beyond a smoke test and operational access controls remain open.

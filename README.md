# DriftWatch

**Find out what changed in a batch, whether forecast errors rose, and why an alert fired.**

DriftWatch is a CPU-only monitoring workbench for hourly bike demand and
numeric CSV comparisons. Replay a known incident or bring two files of
your own. Each run records its evidence and decision together so you can
export the same incident later in PDF, Markdown or JSON.

[Architecture and interview demo](docs/ARCHITECTURE_AND_DEMO.md) ·
[Security triage](docs/SECURITY.md) · [Release evidence](docs/RELEASE_REPORT.md)

### Try the guided demo

After [local setup](#local-setup), run this command from the repository root.

```sh
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Open [the interactive demo](http://127.0.0.1:8501/?demo=1) or choose
**Guided demo** in the dashboard sidebar. Follow one synthetic bike rental
incident from baseline to recovery. Set the shift to zero, restore it to
1.5 standard deviations, then download the sample investigation PDF.
The tour runs without FastAPI, trained artifacts or a database.

![Guided demo comparing hourly demand and investigating a sustained shift](docs/guided-demo.png)

See the [90-second presentation guide](docs/ARCHITECTURE_AND_DEMO.md#90-second-guided-demo)
or [the monitoring overview](docs/dashboard-overview.png).

The [three-minute walkthrough](docs/ARCHITECTURE_AND_DEMO.md#three-minute-local-walkthrough)
starts with two synthetic CSVs. The [local performance study](docs/LOAD_AND_DR_REPORT.md#dw-m037-local-replay-check)
compares identical replay requests before and after the dashboard update.

## Try it locally

After [local setup](#local-setup), activate the environment and run these
commands in separate terminals at the repository root.

```sh
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

```sh
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Open [DriftWatch](http://127.0.0.1:8501) or the [API explorer](http://127.0.0.1:8000/docs).
Keep unauthenticated sessions on loopback. For a fresh checkout, start with
**Data Drift → Compare Custom Reference vs. Current CSV**. This path works
without bike data or model files, even when the API reports degraded status.

### Try a drift simulation

Open **Playground** to start with 600 synthetic observations, or upload a
UTF-8 CSV (5 MiB, up to 100,000 rows). Use unique headers and omit
`cnt`, `instant`, `casual` and `registered`. Choose a varying numeric column.
Rows stay in file order. The detector requires 200 observed values.

1. Set anomalies to zero. Compare a gradual ramp with a sudden shift at
   the same onset and intensity, measured in reference standard deviations.
2. Increase the spike percentage. The seed keeps existing spike locations
   stable. Orange diamonds mark injected values, not inferred anomalies.
3. Compare the signal and distribution charts, KS distance, PSI and mean
   change. **Reset to reference** removes the shift and spikes.

Streamlit processes the CSV in memory. The simulation sends no CSV to
the monitoring API and creates no runs or alerts. The paired samples
share observations, so the p-value is illustrative.

| Question | Where to look | What to check |
| --- | --- | --- |
| What is happening now? | Live | Follow drift, open alerts and recoveries across five sources. |
| What changed? | Data Drift | Inspect flagged features, adjusted p-values and PSI. |
| Which model changed? | Streams | Compare prediction PSI, feature drift and labeled regression errors. |
| Did accuracy fall? | Overview | Compare labeled windows using MAE. A missing value means unknown. |
| Why did we alert? | Alerts | Select a run to inspect ranked shifts, risk contributions and recommended checks. |
| Can we predict failure? | Failure Risk | Review experimental next-window risk only on eligible labeled data. |

### Watch incoming batches

Open **Live** while another client submits monitoring batches. By default
the dashboard polls every 10 seconds for the five most recently active
sources. Choose 5, 10, 30 or 60 seconds, switch off **Auto-refresh** to pause
the timer or use **Refresh now**. Leaving the Live tab stops polling.
This is near-real-time polling of committed results. It does not collect
input data, rerun models, submit batches or resolve alerts.

Pin up to five source IDs to keep quieter streams visible. The picker
suggests recent sources and up to 200 named streams. You can enter an
exact ID such as `stream:rentals-v1:forest-v2` or `batch:default`. Scenario
runs and unnamed CSV uploads are grouped by source, even when their
underlying datasets differ. Use named streams for independent histories.

The chart uses recorded UTC time and the latest 20 runs per source.
Check maximum PSI, prediction PSI, flagged share or anomaly rate. Missing
measurements are unscored. The unresolved count includes INFO, WARNING and
CRITICAL decisions in this history only. A recovery does not acknowledge
an earlier record. Check the recorded timestamps when ingestion is quiet.

The read-only endpoint accepts repeated `source` parameters and a per-source
`depth` from 1 to 50. For example,
`GET /monitor/live?source=batch:a&source=batch:b&depth=10`. It requires a
read or admin key when authentication is enabled. Each timer tick requests
one uncached snapshot. The public reverse-proxy allowlist is unchanged.

### Investigate a recorded incident

Open **Alerts → Report for run**. The analysis and downloads use the same
stored report. Start with the recorded reasons and persistent signals,
then follow the recommended checks. For example, check units and offsets
when the leading numeric mean shifts by at least one reference standard
deviation. This rule guides investigation and does not change alert policy.

**Shift share** divides each flagged feature's Jensen–Shannon divergence
by the total for flagged features with scores. Check absolute JS, PSI,
adjusted p-values and sample counts alongside the ranking. A single flag
can account for 100% even when the shift is small. Untested features are
listed separately.

**Model B contributions** show the signed change in experimental failure
probability relative to replacing one monitoring input with its training
median. These effects can overlap and cannot establish causality. Unlabeled
uploads have no risk attribution. Selecting a report never reruns inference.

## How a run becomes an incident

```mermaid
flowchart LR
    A[Hourly replay] --> B[Frozen Model A]
    B --> C[Window metrics]
    D[Live predictions] --> C
    E[Two numeric CSVs] --> F[Feature drift and anomalies]
    F --> G[Alert policy]
    C --> G
    C -->|Eligible labeled windows| H[Experimental Model B]
    H --> G
    G --> I[(Run and decision)]
    I --> J[Streamlit and reports]
    I --> K[Optional webhook queue]
```

## Release status · v1.8.0-rc1
The [release candidate](docs/GITHUB_RELEASE_v1.8.0-rc1.md) adds fixed-arrival
benchmarks, verified synthetic recovery across hosts and a production Compose
override. Follow the [staging checklist](docs/STAGING_CHECKLIST.md) before
public deployment. Public certificate issuance remains unverified.
See the [load and recovery report](docs/LOAD_AND_DR_REPORT.md) for the
fixed-rate health probe and limits of the local measurements.

In the [Tesla T4 shadow study](docs/MODEL_A_GPU_SHADOW_REPORT.md), LightGBM reduced test
MAE from 30.7463 to 30.5489 (−0.64%) and remains shadow-only. Frozen Model A
continues serving. Model B remains **EXPERIMENTAL**.

In the [offline Model B study](docs/MODEL_B_SHADOW_STUDY.md), a candidate
caught 96 of 164 controlled failures versus 58 for the serving model.
It still missed every gradual-shift failure. The API continues using the
frozen model and its original threshold.

Open **Failure Risk (Experimental) → Model B comparison** for the side-by-side
replay. Hover over scenario bars for detection counts and reliability points
for bin sizes. The dashboard reads packaged aggregates even with no saved runs.
To regenerate them with the study prerequisites, run
`python -m src.risk.shadow_study --dashboard` from the repository root.

To include the two-worker PostgreSQL concurrency check, set
`DRIFTWATCH_PG_TEST_URL` to a PostgreSQL 16 test database where the role
can create schemas and run `pytest -v tests/test_pg_concurrency.py`.
The test starts two local API processes and drops its random schema on exit.
Without a reachable test database it skips.

The pipeline downloads UCI hourly data, validates it and splits rows chronologically.
Model A compares rolling hourly demand regressors. Run
`python -m src.drift.experiments` for the [Train-only drift and anomaly controls](docs/DRIFT_ENGINE_REPORT.md).

## Local setup

For [local verification](docs/RELEASE_REPORT.md), use Python 3.12
from the repository root. The lock covers core, dashboard, API and test packages.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -v
```

The app extra installs web and TestClient dependencies. The real replay test
requires local data and both trained models. See the [service guide](docs/BACKEND_DASHBOARD_REPORT.md)
for startup commands, API examples and database settings.

Run `.\.venv\Scripts\python.exe -m src.data.ingest` to refresh the local CSV,
metadata and [dataset report](docs/DATASET_REPORT.md) from UCI's official ZIP.
Use `src.data.split.chronological_split` for in-memory partitions.

Run `.\.venv\Scripts\python.exe -m src.models.train_model_a` to reproduce the
[Model A report](docs/MODEL_A_REPORT.md) and local model and metrics artifacts.
This command includes the final test evaluation. Keep future tuning on validation.

With the local Model A artifact present, run `.\.venv\Scripts\python.exe -m src.risk.model_b`
to replay [experimental Model B and alerts](docs/MODEL_B_REPORT.md).
This writes the labeled risk model and metrics to ignored artifacts.
Independent production failure logs are still needed.

## Docker Compose quickstart

The API and dashboard share `driftwatch:1.8.0-rc1`. Check the API version at
`/openapi.json` under `info.version`. The opt-in PostgreSQL 16 check uses
the built image, local data and frozen models, and free loopback ports 8000
and 8501. Run `docker compose --profile postgres config --quiet`, then
`docker compose build api` and `pytest -v tests/postgres_check.py` in the
activated environment. The check removes its isolated project and volume.

Run from the repository root with Docker's Linux engine. Build the shared CPU
image once. If the trusted CSV, models and metrics are already present, skip
the three generation commands. They replace local data and artifacts.

```sh
docker compose build api
docker compose run --rm api python -m src.data.ingest
docker compose run --rm api python -m src.models.train_model_a
docker compose run --rm api python -m src.risk.model_b
docker compose up -d --wait
```

Open the [dashboard](http://127.0.0.1:8501) or [API docs](http://127.0.0.1:8000/docs).
Check [health](http://127.0.0.1:8000/health) for missing artifacts. Stop with
`docker compose down`. The host data and artifacts directories persist, including
SQLite at `artifacts/driftwatch.db`. On Linux create both directories with write
access for container UID 1000 before generation. Generated reports inside one-off
containers are temporary. Use local commands to refresh tracked reports.

Keep the service local. Setting any key before startup requires exactly one
`X-API-Key` header on protected routes. With all three unset, access is open
for local development. Health, readiness and API documentation remain public.
Use distinct, nonempty printable ASCII keys without outer whitespace.

| Environment variable | Protected operations |
| --- | --- |
| `DRIFTWATCH_API_KEY` | Admin access to all routes, including alert resolution and webhook administration |
| `DRIFTWATCH_READ_API_KEY` | GET routes including metrics, excluding webhook deliveries |
| `DRIFTWATCH_INGEST_API_KEY` | POST to `/monitor/run`, `/monitor/upload`, `/monitor/compare` and `/monitor/streams` only |

Use `/health` for liveness and `/ready` for database and artifact availability.
The runs and alerts endpoints return pages with `items`, `total`, `limit` and
`offset`. See the [hardening guide](docs/HARDENING_REPORT.md) for password
entry, rate limits and the optional PostgreSQL 16 profile. Model B is
**EXPERIMENTAL**.

## Prometheus scrape

Scrape `GET /metrics` with the read or admin key using an HTTP header.
Keep secrets out of URLs. The endpoint returns Prometheus text format 0.0.4.
`driftwatch_requests_total` counts requests received by this process,
including scrapes and denied requests. Other values come from the database.
Scrape one worker per shared database for these values, or avoid summing
duplicate database samples across workers.

| Metric | Meaning |
| --- | --- |
| `driftwatch_monitor_runs_total` | Committed monitoring runs |
| `driftwatch_active_alerts` | Unresolved alert records across all decision levels |
| `driftwatch_latest_max_psi` | Latest run's maximum PSI, or `NaN` when unavailable |
| `driftwatch_webhook_deliveries_total` | Claimed delivery attempts including retries, even if interrupted |

### Optional Prometheus and Grafana

From the repository root in PowerShell, with Docker Compose supporting
environment-backed secrets (tested with v5.7.0) and
trusted local artifacts, set distinct secrets in the current process.
The example generates temporary values. Store them in your password manager
if you need them beyond this session. Use a separate admin or ingest key for
writes. Configuring only a read key disables authenticated writes.

```powershell
$env:DRIFTWATCH_READ_API_KEY = [guid]::NewGuid().ToString('N')
# First startup only. Reuse the original Grafana password on subsequent starts.
$env:DRIFTWATCH_GRAFANA_PASSWORD = [guid]::NewGuid().ToString('N')
docker compose --profile observability config --quiet
docker compose build api
docker compose --profile observability up -d --wait --wait-timeout 1100
```

Check [Prometheus targets](http://127.0.0.1:9090/targets) for an UP
`driftwatch` job. Open the [Grafana dashboard](http://127.0.0.1:3000/d/driftwatch)
as `admin` with the generated Grafana password. Allow two scrapes for the
request rate. An empty run history has no PSI value. The API receives the
read key via its environment. Prometheus reads the same key from a Compose
secret file and sends `X-API-Key` every 15 seconds. Grafana gets a separate
password file. Avoid printing resolved Compose configuration or logging
secrets. Treat host and Docker access as privileged.

The profile binds both UIs to loopback. Prometheus has no UI authentication.
Keep the Compose network trusted. Use `docker compose --profile observability down`
to stop the services. The named `grafana_data` volume stores Grafana's
SQLite database across restarts and ordinary Compose teardown. Keep the
original password in your password manager. Changing the bootstrap secret
does not rotate an existing admin password. Avoid `down -v` on a stack with
valuable state. That option also removes other Compose-managed volumes.
Prometheus history has no dedicated retention volume in this profile.

On first startup, Grafana runs database migrations and loads plugins.
Check `docker compose --profile observability logs --tail=20 grafana`
for progress. After submitting the [demo comparison](docs/ARCHITECTURE_AND_DEMO.md)
and allowing two scrapes, run `python scripts/grafana_smoke.py` with the
Grafana password in the environment. The Compose health check initializes
the local admin's empty page history before readiness, preserving existing
entries. The mounted secret must match the current admin password on
container creation. The unified storage overrides file enables native
usage reporting without enabling quota enforcement.

On an isolated local Compose project, run
`python scripts/grafana_smoke.py --fresh` to create a temporary Viewer
and team, initialize history, check all five panels and both quota requests
on first use, then delete the team and account. Set COMPOSE_PROJECT_NAME
if you used a custom project name. Install Playwright and its matching
Chromium shell separately. Keep the admin password out of command arguments.

For other local users in the default organization, initialize history
before first login. Run the following command with the account login in
place of USERNAME and pipe its password from a secret manager on stdin
as one LF-terminated line. The helper only creates missing history.

```sh
docker compose --profile observability exec -T grafana sh /etc/grafana/history.sh USERNAME
```

Grafana's dashboard list also queries team search. A Viewer without a
team can receive HTTP 403 there. Assign an appropriate team if list access
is needed. See the [first-visit evidence](docs/RELEASE_REPORT.md#dw-m025--grafana-first-visit).

## Quickstart replay

With the CSV and trained artifacts in place, activate the local Python environment.
For authenticated replay, set `DRIFTWATCH_API_KEY` in the shell before startup.

```sh
docker compose build api
docker compose up -d --wait
python scripts/demo_replay.py --scenario all
```

Refresh [the dashboard](http://127.0.0.1:8501) to see 12 new labeled runs
in Overview and Alerts. Each request records one window from its own scenario.
Use `--scenario gradual` for a single scenario across all windows. Generalization
Benchmark compares the latest bike run with five handwritten digit controls.

## Monitor a CSV and download an incident report

With the UCI reference installed, open **Data Drift → Upload Custom CSV Batch**.
Select a UTF-8 CSV up to 5 MiB and click **Monitor CSV**. Use any nonempty
subset of `temp`, `atemp`, `hum`, `windspeed` in normalized UCI units.
All other headers, including targets and identifiers, are rejected. Use blank
cells for missing values. Drift tests need 200 observations per feature.
Anomalies use complete rows and a training-only Isolation Forest fitted to
the selected columns. Each upload is independent. Model B is unavailable.

In **Overview** or **Alerts**, choose the run on the current page and click
**Export PDF**, **Export Markdown** or **Export JSON**. The report includes the current
resolution timestamp. Treat downloaded reports as sensitive.

PDF export automatically assembles a paginated A4 report in memory at
download time. It uses stored evidence and the same recommendations as
Alerts. It includes the ten most recent decisions for that source through
the chosen run, with their current resolution times. Unnamed CSV comparisons
share a source even across unrelated datasets. Use Streams for a distinct
history per dataset and model. The report ranks drift by JS share and
shows signed experimental risk effects separately when available.
Characters outside the PDF font's Windows-1252 repertoire appear as
Unicode escapes. Use JSON for original identifiers and full precision.

HTTP clients can send one multipart field named `file` with type `text/csv`
to `POST /monitor/upload`, then fetch `GET /monitor/runs/{run_id}/report?format=md`
or use `format=pdf` or `format=json`. Downloads accept read or admin keys
when authentication is enabled. Uploads and
replays share the same quota with pair comparisons. The API retains aggregates
and feature names only.

## Compare two datasets

Open **Data Drift → Compare Custom Reference vs. Current CSV**. Select a
baseline and a current sample, then click **Compare CSVs**. The equivalent
API is `POST /monitor/compare` with multipart fields `reference_file` and
`current_file`. Each file must be a UTF-8 CSV of at most 5 MiB with a
`text/csv` or `application/csv` media type. No UCI files or models are needed.

Use 1–512 distinct printable headers per file, each at most 128 characters.
Header matching is case sensitive after trimming spaces. Keep secrets out of
headers and omit identifiers. Numeric identifiers will be analyzed like
other numbers. Both inputs reject cnt, casual, registered and instant in
any case. Text and mixed-type columns are ignored. Leave missing cells
blank. The API rejects comparisons without shared numeric observations.

Drift needs 200 observed values per feature in each sample. Isolation Forest
fits on complete reference rows and scores complete current rows. Missing
scores are unavailable, never assumed to be zero. Model B is unavailable
for pairs. Use the report controls to download aggregate evidence.

## Monitor multiple datasets and models

Open **Streams → Record a prediction batch**. Enter a dataset ID such as
`rentals-v1` and a model version such as `forest-v2`. Each pair has its own
reference fingerprint, batch sequence and alert streaks. IDs are case
sensitive, start with a letter or digit and allow up to 48 ASCII letters,
digits, underscores, dots or hyphens. Use public identifiers without secrets.
All streams share the application's existing access scopes.

1. Supply a numeric reference CSV with the model's historical `prediction`
   and any numeric inputs. Use at least 200 observed values per column.
2. Provide the current CSV with the same columns. Optionally add `actual`
   for regression errors. Use lowercase reserved names. Predictions must
   be complete. Blank labels are excluded from MAE and RMSE. Neither drift
   nor anomaly scoring sees `actual`. Exclude identifiers, timestamps,
   other target columns and the blocked bike-sharing columns.
3. Submit once per batch, in chronological order. Submissions are append-only
   and can trigger real alerts and webhooks. The first submission pins the
   exact reference bytes by SHA-256. Resubmit the identical file each time
   or use a new versioned ID. Even a line-ending change yields HTTP 409.
   Raw uploads and model binaries are not stored.
4. Repeat with another model's predictions and corresponding reference.
   Compare up to five streams per page over their latest 50 batches.
   **Prediction PSI** measures output shift. **Maximum PSI** and **flagged
   share** include predictions and inputs. The normal alert policy tracks
   drift, anomalies and quality. External-model error metrics are descriptive.
   Model B does not score these streams.

The latest-batch comparison checks the dataset ID and a fingerprint of
ordered numeric inputs and labels, excluding predictions. Verify row identity,
target definition and units separately. Historical batch numbers are local
to each stream. Open **Alerts** for run-specific evidence.

The local API accepts the same two multipart fields and file limits as
`/monitor/compare`. For example, with authentication disabled on loopback,

```sh
curl -F "reference_file=@reference.csv;type=text/csv" -F "current_file=@current.csv;type=text/csv" "http://127.0.0.1:8000/monitor/streams?dataset=rentals-v1&model=forest-v2"
curl "http://127.0.0.1:8000/monitor/streams?limit=50&offset=0"
curl "http://127.0.0.1:8000/monitor/runs?dataset=rentals-v1&model=forest-v2"
```

Use an admin key for the dashboard when authentication is enabled. Read
keys can compare histories and ingest keys can append batches. The public
Caddy allowlist remains unchanged.

## Optional alert webhook

Configure the API environment before startup. Keep all values out of Git.

| Variable | Behavior |
| --- | --- |
| `DRIFTWATCH_ALERT_WEBHOOK_URL` | Omit to disable. Use a trusted HTTPS receiver on a public address. |
| `DRIFTWATCH_WEBHOOK_SECRET` | Optional shared signing secret. Set this for authenticated delivery. |
| `DRIFTWATCH_WEBHOOK_RETRY_WORKER` | Default `false`. Set `true` with a valid destination to poll due rows from API startup. |
| `DRIFTWATCH_WEBHOOK_RETRY_INTERVAL_SECONDS` | Integer wait after each poll, default 15 seconds. Values below 5 fail startup when enabled. |
| `DRIFTWATCH_ALLOW_INSECURE_WEBHOOK` | Only set to `true` in isolated local tests. Permits HTTP and local addresses. |

After commit, WARNING and CRITICAL decisions send a JSON POST with run ID,
timestamp, status, level and reason codes. When signing is enabled, verify
`X-DriftWatch-Signature` using a constant-time comparison with the lowercase
hex HMAC-SHA256 of the exact request bytes and the UTF-8 secret. Enforce
freshness and deduplicate run IDs at the receiver. Allow for delayed retries.
Redirects are disabled. Each attempt has a five-second deadline and each
worker allows at most 16 outstanding sends.

Eligible deliveries enter the database in the alert transaction. The API
tries an immediate send after commit. Inspect `GET /webhooks/deliveries?limit=50&offset=0`
with an admin key. The optional worker and manual `POST /webhooks/retry`
share the same atomic claim and process up to 16 due rows per pass.
The worker polls immediately, then waits between passes. Shutdown wakes
the poller and drains active sends. JSON summaries report `processed`,
`delivered`, `pending` and `exhausted` for completed attempts in that batch.
The manual response counts attempts, including failed sends.
The first two failures become due after 30 and 60 seconds. A 2xx response
marks the row DELIVERED. Three failed attempts mark it EXHAUSTED.
A worker crash consumes the claimed attempt. After the 60-second lease,
another retry call can recover it or mark the last attempt EXHAUSTED.
Retries use the current destination and signing configuration. Review pending
rows before changing receivers. The database stores neither the URL nor secret.

## Review Colab results without changing serving models

Download the ZIP from [the training notebook](notebooks/driftwatch_colab_gpu.ipynb).
Place it at `artifacts/driftwatch_colab_gpu.zip` or extract a trusted export into
`artifacts/` so that `artifacts/colab_gpu/checksums.json` sits next to the reports
and winner files. The directory takes precedence. Replace it as a whole to avoid
mixing runs. Keep the original filenames and omit unrelated files.

Open **Performance & Model A → Colab GPU Shadow Comparison** and click
**Recheck Colab bundle**. The read-only `GET /models/colab-comparison` route
uses the configured API key policy. It checks the notebook format, dataset
hash, split, features, metrics, explanation and manifest. It reads ZIPs
without extraction and hashes checkpoints without executing them. Limits
are 2 MiB per JSON, 64 MiB per checkpoint and 140 MiB per archive.

**VERIFIED** means the reports and hashes are consistent. A manifest bundled
with a model cannot prove its origin. Check the source independently. A CPU
diagnostic is labeled separately. Only the validation winner has a Colab Test
result. These are offline comparisons. No model is promoted or used for live
predictions. Do not rename downloaded files to the serving artifact names.

## Repository map

- `configs/config.yaml` holds dataset, chronological split and future policy settings.
- `src/data/validate.py` checks schema, leakage, row quality and time order.
  Callers supply a logical schema, pass the configured leakage exclusions to
  `validate_features` and unpack timestamp_cols into `validate_chronology`.
  Keep the target out of candidate features separately.
- `src/features/engineer.py` builds calendar, weather and exact hourly lag inputs.
- `src/models/` contains the seasonal estimator and Model A comparison.
- `tests/` contains the validation suite. `docs/` holds the PRD and engineering ledger.
- `backend/` exposes FastAPI and SQLAlchemy storage. `dashboard/` is the Streamlit client.
- Keep raw files in ignored `data/` at the root and generated outputs in `artifacts/`.

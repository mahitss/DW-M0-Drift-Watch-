# DriftWatch

CPU-only research foundation for monitoring hourly bike demand predictions.
The pipeline downloads UCI hourly data, validates it and splits rows chronologically.
Model A compares rolling hourly demand regressors. Run
`python -m src.drift.experiments` for the [Train-only drift and anomaly controls](docs/DRIFT_ENGINE_REPORT.md).

## Local setup

For the [v1.2.0 release candidate](docs/RELEASE_REPORT.md), use Python 3.12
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

Keep the service local. Set `DRIFTWATCH_API_KEY` before startup to require
`X-API-Key` on data and write routes. Without it, access is open. Use
`/health` for liveness and `/ready` for database and artifact availability.
The runs and alerts endpoints return pages with `items`, `total`, `limit` and
`offset`. See the [hardening guide](docs/HARDENING_REPORT.md) for password
entry, rate limits and the optional PostgreSQL 16 profile. Model B is
**EXPERIMENTAL**.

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
**Export Markdown** or **Export JSON**. The report includes the current
resolution timestamp. Treat downloaded reports as sensitive.

HTTP clients can send one multipart field named `file` with type `text/csv`
to `POST /monitor/upload`, then fetch `GET /monitor/runs/{run_id}/report?format=md`
or use `format=json`. Both routes honor the existing key setting. Uploads and
replays share the same quota. The API retains aggregates only.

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

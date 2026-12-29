# DW-M005 | Local monitoring service

This report records DW-M005. For the current access policy, paginated
responses, readiness and PostgreSQL instructions see the
[DW-M007.1 guide](HARDENING_REPORT.md).

DriftWatch exposes the existing monitoring pipeline over HTTP. Streamlit reads
only from FastAPI. Model B is **experimental**. Its controlled replay estimates
are unsuitable for automated production actions. Review the
[Model B findings](MODEL_B_REPORT.md) before interpreting risk or alerts.

## Start locally

Use the repository root as the working directory. Install the application
dependencies once. In a fresh clone generate the ignored data and models in
order. Skip the three generation commands when the trusted artifacts exist.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[app]"
.\.venv\Scripts\python.exe -m src.data.ingest
.\.venv\Scripts\python.exe -m src.models.train_model_a
.\.venv\Scripts\python.exe -m src.risk.model_b
```

Start the API with one worker in one terminal.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

Start the dashboard in another terminal.

```powershell
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Open [Streamlit](http://127.0.0.1:8501) or [interactive API docs](http://127.0.0.1:8000/docs).
Set DRIFTWATCH_API_URL before starting Streamlit to override http://127.0.0.1:8000.
Restart the API after replacing model files or metadata. Load only trusted local joblib files.

## HTTP operations

| Method | Path | Result |
| --- | --- | --- |
| GET | /health | File availability for the dataset and both model binaries |
| GET | /models | Registered metrics JSON, artifact status and experimental designation |
| POST | /monitor/run | Compute and atomically persist a window |
| GET | /monitor/runs | Newest first, including monitoring vectors, risk and decision |
| GET | /drift/features/{run_id} | Test name and statistic, p, q, PSI, JS, Wasserstein, counts and severity |
| GET | /risk/latest | Latest run's labeled status, probability and signed effects when available |
| GET | /alerts | Decision log with UTC resolution times |
| POST | /alerts/{alert_id}/resolve | Idempotent manual acknowledgement, preserving the decision |

Missing IDs and absent run history at /risk/latest return 404. Invalid bodies
return 422. Full monitoring requires the dataset and Model A (503 when absent).
Missing Model B leaves its probability unavailable. Health reports file presence,
not prediction readiness. Model A metrics appear under /models. Current MAE is
in labeled run metrics. No older probability is substituted for an unlabeled run.

### Replay

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/monitor/run -ContentType application/json -Body '{"scenario":"concept","window":5,"labeled_mode":true}'
```

Choose normal, gradual, sudden, concept or recovery and a window from 1 through
12. Each request reconstructs the DW-M004 episode through that window, including
prior decisions and warm-up history. Only the selected window is saved. Unlabeled
replay hides current outcome metrics and risk. Model A still uses historical
counts for its lag features. The dashboard exposes Overview, Data Drift,
Performance & Model A, Failure Risk (Experimental) and Alerts.

### Submitted observations

Use batch instead of scenario. Each observation requires dteday (YYYY-MM-DD),
hr, temp, atemp, hum, windspeed, season, weathersit, workingday and an upstream
prediction. Supply cnt for labeled_mode=true. The four weather measurements may
be null. Each request is a closed batch of at most 200 time-ordered observations.
Fewer than 200 yields INSUFFICIENT_EVIDENCE without a probability. Partial batches
are recorded individually and never buffered for later completion. Use distinct
stream names for independent input sequences. A stream rejects overlapping times.
The last MAE and confirmation state continue across requests and service restarts.
Manual resolution does not reset signal history.

## Storage

DATABASE_URL defaults to sqlite:///artifacts/driftwatch.db. SQLAlchemy Core creates
the following tables at startup. Timestamps are ISO UTC strings.

| Table | Contents |
| --- | --- |
| monitoring_runs | Integer id, indexed source, JSON payload including Model B risk and attributions, JSON stream state |
| feature_drift_results | Composite key of run_id and name, JSON detector output |
| alerts | Integer id, unique run_id, JSON decision, nullable resolved_at |
| model_registry | Model name key and JSON artifact metadata refreshed on startup |

Feature and alert run IDs reference monitoring_runs. Input rows are not retained.
Use a SQLAlchemy PostgreSQL URL with the appropriate installed driver for later
migration. PostgreSQL, migrations and concurrent writers across workers have not
been tested. The writer lock is process-local. Histories currently load in full.
The application is intended for a trusted loopback environment without authentication.

## Verification

Executed `pytest -v` with the local UCI file and trained artifacts present.

```text
======================= 78 passed, 1 warning in 39.43s ========================
```

The warning concerned Starlette's multipart import. The suite includes 14 backend
cases covering strict validation, missing artifacts, empty and short batches,
persistence across restart, alert confirmation and resolution, and real labeled
and unlabeled replay. Without artifacts the real replay test skips.

`python -m py_compile dashboard/app.py` passed. Streamlit AppTest exercised a
loopback Uvicorn server with a temporary SQLite file. All five tabs rendered.
The labeled concept replay at window 5 returned probability 0.7901768321732577,
14 signed effects and two Plotly charts. Clicking Resolve stored a resolution
timestamp, verified by fetching alert history. This checks runtime behavior,
not a browser screenshot or production alert accuracy.

# DriftWatch

CPU-only research foundation for monitoring hourly bike demand predictions.
The pipeline downloads UCI hourly data, validates it and splits rows chronologically.
Model A compares rolling hourly demand regressors. Run
`python -m src.drift.experiments` for the [Train-only drift and anomaly controls](docs/DRIFT_ENGINE_REPORT.md).

## Local setup

From the repository root with Python 3.10+ in PowerShell, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[app]"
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

With the local Model A artifact present, run `python -m src.risk.model_b`
to replay [experimental Model B and alerts](docs/MODEL_B_REPORT.md).
This writes the labeled risk model and metrics to ignored artifacts.
Independent production failure logs are still needed.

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

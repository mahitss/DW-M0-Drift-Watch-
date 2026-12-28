# DriftWatch

CPU-only research foundation for monitoring hourly bike demand predictions.
The current implementation checks in-memory pandas frames. It does no downloading,
training, drift detection or serving.

## Local setup

From the repository root with Python 3.10+ in PowerShell, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pytest -v
```

Tests use synthetic rows. Optional groups ml, monitoring and app are unnecessary.

## Repository map

- `configs/config.yaml` holds dataset, chronological split and future policy settings.
- `src/data/validate.py` checks schema, leakage, row quality and time order.
  Callers supply a logical schema, pass the configured leakage exclusions to
  `validate_features` and unpack timestamp_cols into `validate_chronology`.
  Keep the target out of candidate features separately.
- Other `src` packages reserve space for future reusable logic.
- `tests/` contains the validation suite. `docs/` holds the PRD and engineering ledger.
- `backend/`, `dashboard/` and `notebooks/` are empty scaffolds.
- Keep raw files in ignored `data/` at the root and generated outputs in `artifacts/`.

"""Raw UCI quality rules and training-reference Isolation Forest scoring."""

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from src.features.engineer import BLOCKED


def validate_data_quality(df: pd.DataFrame) -> dict[str, Any]:
    """Report missing cells separately from invalid observed values and row repeats."""
    if df.empty or not df.columns.is_unique:
        raise ValueError("Expected nonempty data with distinct columns")
    invalid = {}
    for name in ("hum", "temp", "atemp", "windspeed", "hr", "weathersit"):
        if name not in df:
            continue
        x = pd.to_numeric(df[name], errors="coerce")
        if name == "hr":
            valid = x.isin(range(24))
        elif name == "weathersit":
            valid = x.isin(range(1, 5))
        else:
            valid = x.between(0, 1)
        invalid[name] = int((df[name].notna() & ~valid).sum())
    return {"out_of_range": invalid, "missing_rates": df.isna().mean().to_dict(),
            "duplicates": int(df.duplicated().sum())}


def _check(x: pd.DataFrame) -> None:
    if x.empty or not x.columns.is_unique or set(x) & set(BLOCKED):
        raise ValueError("Expected distinct, leakage-safe feature columns")
    if not np.isfinite(x.to_numpy(dtype=float)).all():
        raise ValueError("Anomaly features must be finite")


def fit_anomaly_detector(train: pd.DataFrame, contamination: float = .01,
                         random_state: int = 42) -> IsolationForest:
    """Fit only on caller-provided clean training features. Repeated patterns are valid."""
    _check(train)
    if any(validate_data_quality(train)["out_of_range"].values()):
        raise ValueError("Invalid training feature ranges")
    return IsolationForest(contamination=contamination, random_state=random_state,
                           n_jobs=1).fit(train)


def score_anomalies(model: IsolationForest, current: pd.DataFrame) -> dict[str, Any]:
    """Return index-aligned scores and flags. Positive scores indicate anomalies."""
    _check(current)
    scores = pd.Series(-model.decision_function(current), index=current.index)
    flags = scores > 0
    return {"scores": scores, "flags": flags, "anomaly_rate": float(flags.mean())}

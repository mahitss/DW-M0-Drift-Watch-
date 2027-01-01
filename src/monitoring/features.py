"""Monitoring vectors at the close of non-overlapping observation windows."""

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from src.anomaly.detector import score_anomalies, validate_data_quality
from src.data.validate import hourly_timestamps
from src.drift.detectors import evaluate_feature_drift, ks_test

WEATHER = ["temp", "atemp", "hum", "windspeed"]
CATEGORIES = ["season", "weathersit", "workingday"]


def _anomaly_rates(frame, forest, size):
    """Score independent rows together, keeping missing rows in their original window."""
    closed = len(frame) // size * size
    # Bound temporary arrays even when offline experiments pass long histories.
    stride = 12 * size
    for start in range(0, closed, stride):
        weather = frame.iloc[start:min(start + stride, closed)][WEATHER]
        present = weather.notna().all(axis=1).to_numpy()
        counts = present.reshape(-1, size).sum(axis=1)
        if not present.any():
            yield from (np.nan for _ in counts)
            continue
        flags = score_anomalies(forest, weather.loc[present])["flags"].to_numpy()
        offset = 0
        for count in counts:
            yield float(flags[offset:offset + count].mean()) if count else np.nan
            offset += count


def monitoring_windows(observations: pd.DataFrame, predictions: pd.Series,
                       reference: pd.DataFrame, reference_predictions: pd.Series,
                       forest: IsolationForest, config: dict[str, Any],
                       labeled: bool = False, *, previous_mae: float = np.nan,
                       reports: list[dict[str, Any]] | None = None) -> pd.DataFrame:
    """Use a fixed historical reference. Only closed windows emit rows.

    In labeled mode cnt contains actuals available at window close. An incomplete
    label window has unknown MAE. Slope is the change from the preceding window.
    Status is decision metadata, never a predictor. Supply previous_mae for
    continuous streams and reports to retain each underlying feature report.
    """
    size = config["risk"]["window_size"]
    if size < 2 or not observations.index.equals(predictions.index):
        raise ValueError("Check window size and prediction alignment")
    if not reference.index.equals(reference_predictions.index):
        raise ValueError("Reference predictions must align")
    if not np.isfinite(reference_predictions).all():
        raise ValueError("Invalid reference predictions")
    stamps = hourly_timestamps(observations)
    if not stamps.is_unique:
        raise ValueError("Duplicate timestamps")
    cols = WEATHER + CATEGORIES
    rows = []
    previous = previous_mae
    rates = _anomaly_rates(observations, forest, size)
    for end in range(size, len(observations) + 1, size):
        block = observations.iloc[end-size:end]
        pred = predictions.iloc[end-size:end]
        if not np.isfinite(pred).all():
            raise ValueError("Invalid predictions")
        drift = evaluate_feature_drift(reference, block, WEATHER, CATEGORIES, config)
        if reports is not None:
            reports.append(drift)
        summary = drift["summary"]
        tested = [r for r in drift["features"].values() if r["q_value"] is not None]
        psi = [r["psi"] for r in tested]
        numeric = [r for r in tested if r["test"] == "ks"]
        quality = validate_data_quality(block[cols + ["hr"]])
        rate = next(rates)
        row = dict(
            end=stamps[end-1], status=drift["status"],
            drifting_feature_count=summary["flagged"],
            drifting_feature_share=summary["flagged"] / len(tested) if tested else np.nan,
            max_psi=max(psi, default=np.nan), mean_psi=np.mean(psi) if psi else np.nan,
            max_ks=max((r["statistic"] for r in numeric), default=np.nan),
            mean_wasserstein=np.mean([r["wasserstein"] for r in numeric]) if numeric else np.nan,
            prediction_mean=pred.mean(), prediction_std=pred.std(),
            prediction_shift_ks=ks_test(reference_predictions, pred)[0],
            anomaly_rate=rate, missing_rate=np.mean(list(quality["missing_rates"].values())),
            range_error_count=sum(quality["out_of_range"].values()),
        )
        if labeled:
            mae = (block["cnt"] - pred).abs().mean(skipna=False)
            row.update(rolling_mae=mae, error_slope=mae - previous)
            previous = mae
        rows.append(row)
    return pd.DataFrame(rows).set_index("end") if rows else pd.DataFrame()

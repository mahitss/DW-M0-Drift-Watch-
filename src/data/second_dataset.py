"""Offline detector transfer check on scikit-learn's real 8x8 handwritten digits."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

from src.anomaly.detector import fit_anomaly_detector, score_anomalies, validate_data_quality
from src.drift.detectors import evaluate_feature_drift

COLUMNS = ("upper_left", "upper_right", "lower_left", "lower_right")


def load_halves(seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert each image into four 4x4 mean ink densities. Never use class labels."""
    images = load_digits().images
    quadrants = images.reshape(-1, 2, 4, 2, 4).mean(axis=(2, 4)) / 16
    frame = pd.DataFrame(quadrants.reshape(-1, 4), columns=COLUMNS)
    if not np.isfinite(frame).all().all() or not frame.apply(lambda x: x.between(0, 1)).all().all():
        raise ValueError("Expected normalized 8x8 digit intensities")
    ref, current = train_test_split(frame, test_size=.5, random_state=seed)
    return ref, current


def controls(current: pd.DataFrame, minimum: int) -> dict[str, pd.DataFrame]:
    """Perturb independent copies of the same holdout for paired comparisons."""
    batches = {"random_half": current.copy()}
    for name, count in (("single", 1), ("multi", 3)):
        batch = current.copy()
        cols = list(COLUMNS[:count])
        batch[cols] = (batch[cols] + .35).clip(upper=1)
        batches[name] = batch
    missing = current.copy()
    missing.iloc[:90, 0] = np.nan
    batches["missing"] = missing
    batches["small"] = current.iloc[:minimum-1].copy()
    return batches


def evaluate(config: dict) -> dict[str, dict]:
    """Fit the forest once. Keep incomplete rows for quality and marginal drift."""
    seed = config["project"]["random_seed"]
    ref, current = load_halves(seed)
    forest = fit_anomaly_detector(ref, random_state=seed)
    results = {}
    for name, batch in controls(current, config["drift_policy"]["min_sample_size"]).items():
        quality = validate_data_quality(batch)
        drift = evaluate_feature_drift(ref, batch, COLUMNS, [], config)
        complete = batch.dropna()
        scores = score_anomalies(forest, complete)
        results[name] = dict(
            reference=len(ref), rows=len(batch), status=drift["status"],
            tested=drift["summary"]["tested"],
            flags=[col for col, row in drift["features"].items() if row["drift"]],
            missing_upper_left=quality["missing_rates"]["upper_left"],
            duplicates=quality["duplicates"], scored=len(complete),
            anomalies=int(scores["flags"].sum()), anomaly_rate=scores["anomaly_rate"],
        )
    return results


if __name__ == "__main__":
    cfg = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    for scenario, output in evaluate(cfg).items():
        print(scenario, json.dumps(output, allow_nan=False))

"""Deterministic, in-memory drift experiments. No model or persistence dependencies."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.drift.detectors import evaluate_feature_drift


@dataclass(frozen=True)
class Simulation:
    values: pd.Series
    spikes: np.ndarray
    start: int
    diagnostics: dict


def demo():
    rng = np.random.default_rng(41)
    t = np.arange(600)
    return pd.DataFrame({
        "Demand": 100 + 14*np.sin(t*np.pi/24) + rng.normal(0, 5, len(t)),
        "Temperature": 18 + 4*np.sin(t*np.pi/48) + rng.normal(0, 1, len(t)),
    })


def simulate(reference, policy, *, mode, intensity, onset, anomaly_pct, seed):
    """Apply a step or ramp and independent signed spikes in reference SD units."""
    if mode not in ("Gradual", "Sudden") or not -4 <= intensity <= 4:
        raise ValueError("Invalid shift settings.")
    if not 0 <= onset <= 90 or not 0 <= anomaly_pct <= 20:
        raise ValueError("Invalid onset or anomaly percentage.")
    original = reference.to_numpy(dtype=float, copy=True)
    valid = np.flatnonzero(~np.isnan(original))
    if len(valid) < 2 or not np.isfinite(original[valid]).all():
        raise ValueError("Choose a feature with at least two finite observations.")
    scale = original[valid].std(ddof=1)
    if scale == 0 or np.ptp(original[valid]) == 0:
        raise ValueError("Choose a feature with some variation to simulate a shift.")
    start = len(original) * onset // 100
    changed = original.copy()
    shift = intensity * scale
    if mode == "Gradual":
        shift = np.linspace(0, shift, len(original) - start)
    changed[start:] += shift
    locations, signs = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(2)]
    count = round(len(valid) * anomaly_pct / 100)
    spikes = locations.permutation(valid)[:count]
    changed[spikes] += signs.choice([-1, 1], size=count) * 6 * scale
    values = pd.Series(changed, index=reference.index, name=reference.name)
    result = evaluate_feature_drift(reference.to_frame("value"), values.to_frame("value"),
                                    ["value"], [], policy)
    return Simulation(values, spikes, start, result["features"]["value"])

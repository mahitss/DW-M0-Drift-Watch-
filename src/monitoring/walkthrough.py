"""Independent, synthetic walkthrough. Does not access models, runs or the API."""
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.alerts.engine import AlertEngine
from src.anomaly.detector import fit_anomaly_detector, score_anomalies
from src.drift.detectors import evaluate_feature_drift
from src.explainability.incident import analyze_incident


def replay(intensity: float):
    """Rebuild the four windows in order so navigation cannot change alert state."""
    if not 0 <= intensity <= 3:
        raise ValueError("Expected a shift of 0 to 3 standard deviations")
    config = yaml.safe_load((Path(__file__).resolve().parents[2] / "configs/config.yaml").read_text())
    policy = AlertEngine(config)
    rng = np.random.default_rng(46)

    def sample(n):
        hour = np.arange(n) % 24
        return pd.DataFrame({
            "Demand": 100 + 24*np.sin((hour-8)*np.pi/12) + rng.normal(0, 8, n),
            "Temperature": 18 + 5*np.sin((hour-9)*np.pi/12) + rng.normal(0, 2, n),
            "Wind": rng.gamma(4, 2, n),
        })

    reference = sample(1200)
    detector = fit_anomaly_detector(reference)
    windows = []
    for i, ramp in enumerate((0, np.linspace(0, 1, 240), 1, 0), 1):
        current = sample(240)
        current["Demand"] += ramp * intensity * reference.Demand.std()
        current["Temperature"] += ramp * intensity * .3 * reference.Temperature.std()
        result = evaluate_feature_drift(reference, current, list(reference), [], config)
        features = [dict(name=k, **v) for k, v in result["features"].items()]
        rate = float(score_anomalies(detector, current)["anomaly_rate"])
        decision = policy.update(result["status"], anomaly_rate=rate)
        run = dict(id=i, source="SYNTHETIC DEMO / rentals", window=i, rows=len(current),
                   created_at=f"2025-01-{1+10*(i-1):02}T00:00:00+00:00", status=result["status"],
                   metrics=dict(max_psi=max(f["psi"] for f in features), anomaly_rate=rate,
                                scored_count=len(current), range_error_count=0, missing_count=0),
                   decision=decision, risk=dict(status="UNAVAILABLE", probability=None, attributions={}))
        alert = dict(decision, run_id=i, created_at=run["created_at"], resolved_at=None)
        report = dict(run=run, alert=alert, features=features)
        windows.append(dict(frame=current, report=report, analysis=analyze_incident(report)))
    return reference, windows

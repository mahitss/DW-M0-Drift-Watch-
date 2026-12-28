"""Experimental next-window risk on controlled, time-separated UCI replays."""

import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (auc, brier_score_loss, f1_score, precision_recall_curve,
                             precision_score, recall_score, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from src.alerts.engine import AlertEngine
from src.anomaly.detector import fit_anomaly_detector
from src.data.split import chronological_split
from src.explainability.explain import explain_risk
from src.features.engineer import build_features
from src.monitoring.features import WEATHER, monitoring_windows
from src.risk.calibration import CalibratedRisk


def degraded(mae: float, baseline: float, policy: dict) -> bool:
    """Both relative and absolute increases must strictly exceed policy."""
    return bool(mae > baseline * (1 + policy["alpha"]) and mae - baseline > policy["delta"])


def next_window(z: pd.DataFrame, baseline: float, policy: dict) -> tuple[pd.DataFrame, pd.Series]:
    """Pair only within one ordered episode. Do not bridge missing future labels."""
    if not z.index.is_unique or not z.index.is_monotonic_increasing:
        raise ValueError("Windows must be strictly ordered")
    future = z.rolling_mae.shift(-1).dropna()
    y = future.map(lambda mae: int(degraded(mae, baseline, policy)))
    return z.loc[y.index].drop(columns="status"), y


def metrics(y: pd.Series, probabilities: np.ndarray, threshold: float = .5) -> dict:
    """Trapezoidal PR area. Undefined class-conditional rates are null."""
    pred = probabilities >= threshold
    both = y.nunique() == 2
    precision, recall, _ = precision_recall_curve(y, probabilities) if both else (None, None, None)
    return dict(precision=float(precision_score(y, pred, zero_division=0)),
                recall=float(recall_score(y, pred)) if y.any() else None,
                f1=float(f1_score(y, pred, zero_division=0)),
                pr_auc=float(auc(recall, precision)) if both else None,
                roc_auc=float(roc_auc_score(y, probabilities)) if both else None,
                brier=float(brier_score_loss(y, probabilities)),
                false_alarm_rate=float(pred[y == 0].mean()) if (y == 0).any() else None)


def fit_models(train: pd.DataFrame, y: pd.Series, cal: pd.DataFrame, labels: pd.Series,
               seed: int = 42) -> dict[str, CalibratedRisk]:
    """Fit preprocessors exclusively on fit episodes and sigmoid on calibration."""
    candidates = {
        "LogisticRegression": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                             LogisticRegression(random_state=seed, max_iter=1000)),
        "RandomForest": make_pipeline(SimpleImputer(strategy="median"),
                                      RandomForestClassifier(n_estimators=150, min_samples_leaf=3,
                                                             random_state=seed, n_jobs=1)),
    }
    return {name: CalibratedRisk(model, train, y, cal, labels)
            for name, model in candidates.items()}


def scenarios(block: pd.DataFrame, size: int, strength: float) -> dict[str, pd.DataFrame]:
    """One warm-up window and five independent trajectories on this time block."""
    step = np.arange(len(block)) // size - 1
    progress = np.clip(step / step.max(), 0, 1)
    episodes = {"normal": block.copy()}
    for name, weight in {"gradual": progress, "sudden": (progress >= .4),
                         "concept": (progress >= .25), "recovery": (step >= 0) * (1-progress)}.items():
        frame = block.copy()
        magnitude = strength * weight
        if name != "concept":
            frame["hum"] *= 1 - .8 * magnitude
            frame["temp"] *= 1 - .6 * magnitude
        if name in {"concept", "recovery"}:
            # Conditional demand changes at peak hours. Recompute all later lags.
            peak = frame.hr.isin([7, 8, 9, 16, 17, 18])
            frame["cnt"] += np.rint(300 * magnitude * peak).astype(int)
        episodes[name] = frame
    return episodes


def run() -> None:
    config = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    policy = config["risk"]
    size = policy["window_size"]
    split = config["split"]
    raw = pd.read_csv("data/raw/hour.csv")
    train, val, test = chronological_split(raw, split["train"], split["val"], split["test"])
    if (train.rows, val.rows, test.rows) != (12165, 2606, 2608) or size != 200:
        raise ValueError("Replay requires the frozen DW-M001.2 split and 200-row windows")
    model_a = joblib.load("artifacts/model_a.joblib")

    def predict(frame: pd.DataFrame) -> pd.Series:
        return pd.Series(model_a.predict(build_features(frame)), index=frame.index)

    ref = train.frame
    ref_pred = predict(ref)
    forest = fit_anomaly_detector(ref[WEATHER])
    base = val.frame.iloc[:size]
    base_pred = predict(pd.concat([ref.tail(size), base])).loc[base.index]
    baseline = float((base.cnt - base_pred).abs().mean())
    print(f"baseline_mae={baseline:.8f} size={size} alpha={policy['alpha']} delta={policy['delta']}")

    def replay(stage: str, block: pd.DataFrame, strength: float) -> tuple:
        pairs, windows = [], {}
        for name, episode in scenarios(block, size, strength).items():
            z = monitoring_windows(episode.iloc[size:], predict(episode).iloc[size:],
                                   ref, ref_pred, forest, config, labeled=True)
            windows[name] = z
            pairs.append(next_window(z, baseline, policy))
        x, y = [pd.concat(items, ignore_index=True) for items in zip(*pairs)]
        print(f"{stage}: pairs={len(y)} failures={int(y.sum())} "
              f"episodes={len(windows)} strength={strength}")
        return x, y, windows

    x, y, _ = replay("fit", val.frame.iloc[size:8*size], .85)
    cal, labels, _ = replay("calibration", val.frame.iloc[8*size:13*size], 1.0)
    models = fit_models(x, y, cal, labels, config["project"]["random_seed"])
    # Predeclare the interpretable baseline as the artifact, never select on holdout.
    chosen = "LogisticRegression"
    selected = models[chosen]
    held, truth, episodes = replay("held_out", test.frame.iloc[:13*size], .95)
    results: dict[str, Any] = {}
    for name, model in models.items():
        probs = model.predict_proba(held)[:, 1]
        results[name] = metrics(truth, probs, policy["risk_threshold"])
        print(name, "sigmoid=" + str(model.calibrator is not None), json.dumps(results[name]))
    effects = explain_risk(selected, held.iloc[[0]]).head(3).to_dict()
    print("artifact", chosen, "training-median replacement, first held-out row", json.dumps(effects))
    alerts = {}
    for name, z in episodes.items():
        engine = AlertEngine(config)
        risks = selected.predict_proba(z.drop(columns="status"))[:, 1]
        alerts[name] = [engine.update(
            row.status, risk=float(risk), anomaly_rate=row.anomaly_rate,
            missing_rate=row.missing_rate, range_error_count=row.range_error_count,
            degraded=degraded(row.rolling_mae, baseline, policy)
        )["level"] for row, risk in zip(z.itertuples(), risks)]
        print(name, " ".join(alerts[name]))
    control = AlertEngine(config)
    sequence = [control.update(s)["level"] for s in
                ["NO_DRIFT", "DRIFT", "DRIFT", "NO_DRIFT", "INSUFFICIENT_EVIDENCE"]]
    print("policy", " ".join(sequence))
    out = Path("artifacts")
    joblib.dump(selected, out / "model_b.joblib")
    record = dict(experimental=True, selected=chosen, policy=policy, baseline=baseline,
                  features=list(x), results=results, effects=effects, alerts=alerts, control=sequence)
    (out / "model_b_metrics.json").write_text(json.dumps(record, indent=2, allow_nan=False),
                                              encoding="utf-8")


if __name__ == "__main__":
    with threadpool_limits(limits=2):
        run()

"""Experimental next-window risk on controlled, time-separated UCI replays."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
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
               seed: int = 42, *, include_hist: bool = False) -> dict[str, CalibratedRisk]:
    """Fit preprocessors exclusively on fit episodes and sigmoid on calibration."""
    candidates = {
        "LogisticRegression": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                             LogisticRegression(random_state=seed, max_iter=1000)),
        "RandomForest": make_pipeline(SimpleImputer(strategy="median"),
                                      RandomForestClassifier(n_estimators=150, min_samples_leaf=3,
                                                             random_state=seed, n_jobs=1)),
    }
    if include_hist:
        candidates["HistGradientBoosting"] = make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(random_state=seed, min_samples_leaf=5,
                                           early_stopping=False))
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


def select_threshold(labels: pd.Series, scores: np.ndarray, max_far: float = .25) -> float:
    """Maximize calibration recall, then minimize FAR, then prefer higher cutoffs."""
    y = np.asarray(labels)
    p = np.asarray(scores, dtype=float)
    if y.ndim != 1 or p.shape != y.shape or set(y) != {0, 1}:
        raise ValueError("Aligned calibration scores and both binary classes required")
    if not 0 <= max_far <= 1 or not ((p >= 0) & (p <= 1)).all():
        raise ValueError("Invalid probabilities or FAR budget")
    feasible = []
    for cutoff in np.unique(np.append(p, 1.0)):
        predicted = p >= cutoff
        far = predicted[y == 0].mean()
        if far <= max_far:
            feasible.append((predicted[y == 1].mean(), -far, float(cutoff)))
    if not feasible:
        raise ValueError("No feasible probability cutoff")
    return max(feasible)[2]


def expanded_episodes(block: pd.DataFrame, size: int, seed: np.random.SeedSequence,
                      repetitions: int, control: bool = True):
    """Independent intervention draws conditional on a shared chronological block."""
    if control:
        yield "normal", block.copy()
    n = len(block) - size
    t = np.arange(len(block)) - size
    for i, child in enumerate(seed.spawn(4 * repetitions)):
        family = ("gradual", "sudden", "concept", "recovery")[i % 4]
        rng = np.random.default_rng(child)
        intensity = rng.uniform(.25, 1.)
        onset = rng.integers(0, int(.65 * n))
        duration = rng.integers(int(.20 * n), int(.65 * n) + 1)
        progress = (t - onset) / duration
        weight = intensity * ((progress >= 0) & (progress < 1))
        if family == "gradual":
            weight *= progress
        elif family == "recovery":
            weight *= 1 - progress
        episode = block.copy()
        if family != "concept":
            episode["hum"] *= 1 - .8 * weight
            episode["temp"] *= 1 - .6 * weight
        if family in {"concept", "recovery"}:
            peak = episode.hr.isin([7, 8, 9, 16, 17, 18])
            episode["cnt"] += np.rint(300 * weight * peak).astype(int)
        yield f"{family}-{i // 4}", episode


def operating_points(models: dict[str, CalibratedRisk], calibration: pd.DataFrame,
                     labels: pd.Series) -> dict[str, float]:
    """Select one cutoff per frozen classifier without an evaluation input."""
    return {name: select_threshold(labels, model.predict_proba(calibration)[:, 1])
            for name, model in models.items()}


def run(tune: bool = False) -> None:
    config = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    policy = config["risk"]
    size = policy["window_size"]
    split = config["split"]
    raw = pd.read_csv("data/raw/hour.csv")
    if tune:
        meta = json.loads(Path("artifacts/model_a_metrics.json").read_text(encoding="utf-8"))
        if hashlib.sha256(Path("data/raw/hour.csv").read_bytes()).hexdigest() != meta["sha256"]:
            raise ValueError("Source differs from the Model A snapshot")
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

    def replay(stage: str, trajectories) -> tuple:
        pairs, windows = [], {}
        for name, episode in trajectories:
            z = monitoring_windows(episode.iloc[size:], predict(episode).iloc[size:],
                                   ref, ref_pred, forest, config, labeled=True)
            windows[name] = z
            pairs.append(next_window(z, baseline, policy))
        x, y = [pd.concat(items, ignore_index=True) for items in zip(*pairs)]
        positive = sum(bool(target.any()) for _, target in pairs)
        print(f"{stage}: pairs={len(y)} failures={int(y.sum())} "
              f"episodes={len(windows)} episodes_with_failure={positive}")
        return x, y, windows

    fit_block = val.frame.iloc[size:8*size]
    cal_block = val.frame.iloc[8*size:13*size]
    if tune:
        seed = config["project"]["random_seed"]
        streams = np.random.SeedSequence(seed).spawn(4)
        print("EXPERIMENTAL | recall subject to calibration FAR <= 0.25", flush=True)
        x, y, _ = replay("fit", expanded_episodes(fit_block, size, streams[0], 5))
        cal, labels, _ = replay("sigmoid", expanded_episodes(cal_block, size, streams[1], 3, False))
        models = fit_models(x, y, cal, labels, seed, include_hist=True)
        tune_x, tune_y, _ = replay("cutoff", expanded_episodes(cal_block, size, streams[2], 5))
        cutoffs = operating_points(models, tune_x, tune_y)
        for name, model in models.items():
            score = metrics(tune_y, model.predict_proba(tune_x)[:, 1], cutoffs[name])
            print(f"{name} threshold={cutoffs[name]} calibration_recall={score['recall']} "
                  f"calibration_FAR={score['false_alarm_rate']}", flush=True)
        # Never pass held-out data to the fitter, calibrator or threshold search.
        held, truth, _ = replay("held_out", expanded_episodes(
            test.frame.iloc[:13*size], size, streams[3], 5))
        for name, model in models.items():
            probs = model.predict_proba(held)[:, 1]
            for label, threshold in (("default", .5), ("selected", cutoffs[name])):
                print(name, label, threshold, json.dumps(metrics(truth, probs, threshold)))
        return

    x, y, _ = replay("fit", scenarios(fit_block, size, .85).items())
    cal, labels, _ = replay("calibration", scenarios(cal_block, size, 1.).items())
    models = fit_models(x, y, cal, labels, config["project"]["random_seed"])
    # Predeclare the interpretable baseline as the artifact, never select on holdout.
    chosen = "LogisticRegression"
    selected = models[chosen]
    held, truth, episodes = replay("held_out", scenarios(test.frame.iloc[:13*size], size, .95).items())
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true", help="Run non-deploying operating-point study")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(tune=args.tune)

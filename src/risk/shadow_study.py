"""DW-M038. Read-only, CPU-only Model B study. Run from the repository root."""

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from src.anomaly.detector import fit_anomaly_detector
from src.data.split import chronological_split
from src.features.engineer import build_features
from src.monitoring.features import WEATHER, monitoring_windows
from src.risk.model_b import expanded_episodes, metrics, next_window, select_threshold

SIZE = 200
SEED = 38
FAR_CAP = .25


def development_blocks(validation):
    """Reserve the first window for the baseline. Include separate warm-ups."""
    if len(validation) != 2606:
        raise ValueError("Expected frozen validation partition")
    return tuple(validation.iloc[i*SIZE:(i+4)*SIZE] for i in (1, 5, 9))


def episodes(block, seed, repetitions):
    """Four original families plus sustained demand shifts and random bursts."""
    original, extra = seed.spawn(2)
    yield from expanded_episodes(block, SIZE, original, repetitions)
    t = np.arange(len(block)) - SIZE
    for i, child in enumerate(extra.spawn(3 * repetitions)):
        family = ("surge", "contraction", "volatility")[i % 3]
        rng = np.random.default_rng(child)
        start = rng.integers(0, (len(block) - SIZE) // 2)
        stop = start + rng.integers(SIZE, len(block) - SIZE + 1)
        active = (t >= start) & (t < stop)
        intensity = rng.uniform(.2, .9)
        if family == "volatility":
            change = rng.uniform(-1, 1, len(t))
        else:
            change = 1 if family == "surge" else -1
        modified = block.copy()
        modified["cnt"] = np.rint(block.cnt * (1 + active * intensity * change)).astype(int)
        yield f"{family}-{i // 3}", modified


def residual_windows(actual, predicted):
    """Only completed observations. The last quarter captures late onset."""
    if not actual.index.equals(predicted.index) or len(actual) % SIZE:
        raise ValueError("Expected aligned closed windows")
    errors = (actual - predicted).to_numpy().reshape(-1, SIZE)
    if not np.isfinite(errors).all():
        raise ValueError("Missing observations")
    absolute = np.abs(errors)
    return pd.DataFrame({
        "rolling_mae": absolute.mean(axis=1),
        "late_mae": absolute[:, -50:].mean(axis=1),
        "absolute_bias": np.abs(errors.mean(axis=1)),
        "late_bias": np.abs(errors[:, -50:].mean(axis=1)),
        "tail": np.quantile(absolute, .9, axis=1),
        "status": "closed",
    }, index=actual.index[SIZE-1::SIZE])


def reliability(y, p):
    """Observed frequency at the mean forecast of each occupied quintile-width bin."""
    bins = np.minimum((p * 5).astype(int), 4)
    return [dict(count=int(mask.sum()), predicted=float(p[mask].mean()),
                 observed=float(y.to_numpy()[mask].mean()))
            for mask in (bins == i for i in range(5)) if mask.any()]


def summarize(y, p, cutoff):
    result = metrics(y, p, cutoff)
    bins = np.minimum((p * 5).astype(int), 4)
    result["ece5"] = sum(abs(float((p[bins == i] - y.to_numpy()[bins == i]).sum()))
                         for i in range(5)) / len(y)
    result["log_loss"] = float(log_loss(y, p, labels=[0, 1]))
    result["mean_probability"] = float(p.mean())
    result["tp"] = int(((p >= cutoff) & (y == 1)).sum())
    result["fp"] = int(((p >= cutoff) & (y == 0)).sum())
    return result


def choose(fit, calibration, selection):
    """Fit scores, fit sigmoid, then choose a model and cutoff on later rows."""
    x, y = fit
    cx, cy = calibration
    sx, sy = selection
    if any(set(labels) != {0, 1} for labels in (y, cy, sy)):
        raise ValueError("Each development stage requires both classes")
    candidates = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(C=.3, max_iter=1000)),
        "forest": RandomForestClassifier(n_estimators=200, min_samples_leaf=6,
                                         random_state=SEED, n_jobs=1),
    }
    choices = []
    for name, model in candidates.items():
        model.fit(x, y)
        sigmoid = LogisticRegression().fit(model.predict_proba(cx)[:, 1:], cy)
        raw = model.predict_proba(sx)[:, 1:]
        for method, transform in (("raw", None), ("sigmoid", sigmoid)):
            p = raw[:, 0] if transform is None else transform.predict_proba(raw)[:, 1]
            cutoff = select_threshold(sy, p, FAR_CAP)
            score = summarize(sy, p, cutoff)
            print("selection", name, method, cutoff, json.dumps(score), flush=True)
            rank = (-score["recall"], brier_score_loss(sy, p), score["false_alarm_rate"])
            choices.append((rank, name, method, model, transform, cutoff))
    return min(choices, key=lambda entry: entry[0])[1:]


def study_inputs():
    cfg = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    policy = cfg["risk"]
    csv = Path("data/raw/hour.csv")
    meta = json.loads(Path("artifacts/model_a_metrics.json").read_text(encoding="utf-8"))
    if hashlib.sha256(csv.read_bytes()).hexdigest() != meta["sha256"]:
        raise ValueError("Unexpected UCI source")
    split = cfg["split"]
    train, val, test = chronological_split(pd.read_csv(csv), split["train"], split["val"], split["test"])
    if (train.rows, val.rows, test.rows, policy["window_size"]) != (12165, 2606, 2608, SIZE):
        raise ValueError("Expected frozen split and window size")
    a = joblib.load("artifacts/model_a.joblib")

    def predict(frame):
        return pd.Series(a.predict(build_features(frame)), index=frame.index)

    ref = train.frame
    base = val.frame.iloc[:SIZE]
    baseline = float((base.cnt - predict(pd.concat([ref.tail(SIZE), base])).iloc[SIZE:]).abs().mean())
    print("EXPERIMENTAL baseline", baseline, flush=True)
    return cfg, train, val, test, predict, baseline


def run():
    cfg, train, val, test, predict, baseline = study_inputs()
    policy = cfg["risk"]
    ref = train.frame
    seeds = np.random.SeedSequence(SEED).spawn(4)

    def replay(stage, block, seed, repetitions, comparator=None):
        pairs, frozen, families = [], [], []
        for name, frame in episodes(block, seed, repetitions):
            current = frame.iloc[SIZE:]
            pred = predict(frame).iloc[SIZE:]
            x, y = next_window(residual_windows(current.cnt, pred), baseline, policy)
            pairs.append((x, y))
            families.extend([name.split("-")[0]] * len(y))
            if comparator is not None:
                z = monitoring_windows(current, pred, ref, ref_pred, forest, cfg, labeled=True)
                inputs, truth = next_window(z, baseline, policy)
                np.testing.assert_array_equal(truth.to_numpy(), y.to_numpy())
                frozen.append(comparator.predict_proba(inputs)[:, 1])
        data = tuple(pd.concat(parts, ignore_index=True) for parts in zip(*pairs))
        print(stage, len(pairs), "episodes", len(data[1]), "pairs", int(data[1].sum()),
              "failures", flush=True)
        return data, frozen, np.array(families)

    development = [replay(stage, block, seed, 16)[0] for stage, block, seed in zip(
        ("fit", "calibrate", "select"), development_blocks(val.frame), seeds[:3])]
    name, method, model, transform, cutoff = choose(*development)
    print("LOCKED", name, method, cutoff, flush=True)
    ref_pred = predict(ref)
    forest = fit_anomaly_detector(ref[WEATHER])
    b = joblib.load("artifacts/model_b.joblib")
    (x, y), frozen, families = replay("evaluation", test.frame.iloc[:13*SIZE], seeds[3], 8, b)
    raw = model.predict_proba(x)[:, 1:]
    p = raw[:, 0] if transform is None else transform.predict_proba(raw)[:, 1]
    snapshot = dict(pairs=len(y), failures=int(y.sum()), model=name, mapping=method)
    for label, probs, threshold in (("frozen", np.concatenate(frozen), policy["risk_threshold"]),
                                    ("raw", raw[:, 0], .5), ("candidate", p, cutoff)):
        overall = summarize(y, probs, threshold)
        print(label, json.dumps(overall, allow_nan=False))
        snapshot[label] = dict(cutoff=float(threshold), scores=overall, families={})
        if label != "raw":
            snapshot[label]["bins"] = reliability(y, probs)
        for family in np.unique(families):
            mask = families == family
            score = summarize(y[mask], probs[mask], threshold)
            print(label, family, int(y[mask].sum()), score["tp"], score["fp"])
            snapshot[label]["families"][family] = dict(failures=int(y[mask].sum()), tp=score["tp"])
    return snapshot


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--dashboard", action="store_true", help="Refresh the aggregate replay snapshot")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        result = run()
    if args.dashboard:
        Path("dashboard/model_b_shadow.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")

"""DW-M040 offline only. No model writes or dashboard updates."""
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from src.data.validate import hourly_timestamps
from src.risk.model_b import next_window, select_threshold
from src.risk.shadow_study import (FAR_CAP, SEED, SIZE, development_blocks, episodes,
                                   residual_windows, study_inputs, summarize)


def trend(frame):
    """Two trailing weather windows. No intervention metadata enters the score."""
    gap = frame.atemp - frame.temp
    recent = gap.rolling(24).mean()
    return recent - gap.shift(24).rolling(176).mean()


def temporal_windows(frame, predicted):
    """One episode after warm-up. Cold starts use only available history."""
    if not frame.index.equals(predicted.index) or not frame.index.is_unique:
        raise ValueError("Misaligned observations")
    hourly_timestamps(frame)
    z = residual_windows(frame.cnt, predicted)
    errors = (frame.cnt - predicted).to_numpy().reshape(-1, SIZE)
    z["slope"] = np.abs(errors[:, -50:]).mean(1) - np.abs(errors[:, :50]).mean(1)
    z["signed_bias"] = errors.mean(1)
    z["weather_trend"] = trend(frame).loc[z.index]
    z["weather_gap"] = (frame.atemp - frame.temp).rolling(SIZE).mean().loc[z.index]
    for col in ("rolling_mae", "signed_bias", "weather_gap"):
        z[col + "_change"] = z[col].diff().fillna(0)
        z[col + "_mean"] = z[col].rolling(3, min_periods=1).mean()
    return z


def fit_locked(fit, selection):
    """Fix the operating point before any evaluation replay."""
    x, y = fit
    sx, sy = selection
    model = make_pipeline(StandardScaler(), LogisticRegression(C=.3, max_iter=1000))
    model.fit(x, y)
    cutoff = select_threshold(sy, model.predict_proba(sx)[:, 1], FAR_CAP)
    return model, float(cutoff)


def warning(frame, control, labels, limit):
    """Use intervention onset and future labels only to grade the causal alarm."""
    times = hourly_timestamps(frame)
    score = trend(frame).to_numpy()
    alarms = score > limit
    changed = (frame.temp != control.temp).to_numpy()
    hits = np.flatnonzero(alarms & changed)
    failures = np.flatnonzero(labels)
    result = dict(target_windows=(failures + 1).tolist(),
                  onset=int(np.argmax(changed)) if changed.any() else None,
                  alarms=int(alarms.sum()), clean=int((~changed & np.isfinite(score)).sum()),
                  false=int((alarms & ~changed).sum()), detected=bool(len(hits)))
    if len(hits):
        first = hits[0]
        result["delay_hours"] = (times[first] - times[np.flatnonzero(changed)[0]]).total_seconds()/3600
        if len(failures):
            start = (failures[0] + 1) * SIZE
            result["lead_hours"] = (times[start] - times[first]).total_seconds()/3600
    return result


def rising_error(errors, baseline, policy):
    """Watch for sustained growth halfway to the failure boundary."""
    recent = errors.abs().rolling(50).mean()
    margin = max(policy["alpha"] * baseline, policy["delta"])
    rising = (recent > recent.shift(50)) & (recent > baseline + margin/2)
    return rising.rolling(12).sum().eq(12)


def demand_ramps(block, predict, baseline, policy, locked, control_targets, seed_id):
    """Secondary stress test with persistent gradual demand growth."""
    pairs, onsets, leads, flags = [], [], [], []
    t = np.arange(len(block)) - SIZE
    for seed in np.random.SeedSequence(seed_id).spawn(32):
        rng = np.random.default_rng(seed)
        start = rng.integers(SIZE, 4*SIZE)
        duration = rng.integers(4*SIZE, 8*SIZE)
        factor = 1 + rng.uniform(.5, 1.25) * np.clip((t - start)/duration, 0, 1)
        frame = block.copy()
        frame["cnt"] = np.rint(frame.cnt * factor).astype(int)
        current = frame.iloc[SIZE:]
        pred = predict(frame).iloc[SIZE:]
        x, y = next_window(temporal_windows(current, pred), baseline, policy)
        pairs.append((x, y))
        watch = rising_error(current.cnt - pred, baseline, policy).to_numpy()
        flags.extend(watch.reshape(-1, SIZE)[:-1].any(axis=1))
        # Grade the first new failing window only, excluding failures also
        # present in the control. Alarms must precede the window start.
        new = sorted(set(np.flatnonzero(y) + 1) - control_targets)
        if new:
            times = hourly_timestamps(current)
            i = new[0]
            onsets.append((x.iloc[[i-1]], (times[i*SIZE] - times[i*SIZE-1]).total_seconds()/3600))
            hits = np.flatnonzero(watch[(i-1)*SIZE:i*SIZE]) + (i-1)*SIZE
            hits = hits[hits > start]
            if len(hits):
                leads.append((times[i*SIZE] - times[hits[0]]).total_seconds()/3600)
    x, y = (pd.concat(parts, ignore_index=True) for parts in zip(*pairs))
    if seed_id == 42:
        print("hourly watch", len(leads), "of", len(onsets), "median hours",
              float(np.median(leads)) if leads else None, "false windows",
              int(np.sum(np.array(flags) & (y == 0))), "of", int((y == 0).sum()))
    for name, (model, cutoff, cols) in locked.items():
        p = model.predict_proba(x[cols])[:, 1]
        leads = [lead for row, lead in onsets if model.predict_proba(row[cols])[0, 1] >= cutoff]
        print(name, "demand ramps", len(y), int(y.sum()), "first new caught", len(leads),
              "of", len(onsets), "median hours", float(np.median(leads)) if leads else None,
              json.dumps(summarize(y, p, cutoff), allow_nan=False))


def run():
    cfg, train, val, test, predict, baseline = study_inputs()
    seeds = np.random.SeedSequence(SEED).spawn(4)
    limit = float(trend(train.frame).quantile(.99))

    def replay(block, seed, repeats, audit=None):
        pairs, families = [], []
        for name, frame in episodes(block, seed, repeats):
            current = frame.iloc[SIZE:]
            pred = predict(frame).iloc[SIZE:]
            z = temporal_windows(current, pred)
            x, y = next_window(z, baseline, cfg["risk"])
            pairs.append((x, y))
            family = name.split("-")[0]
            families.extend([family] * len(y))
            if audit is not None and family in {"normal", "gradual"}:
                audit[name] = warning(current, block.iloc[SIZE:], y, limit)
        x, y = (pd.concat(parts, ignore_index=True) for parts in zip(*pairs))
        return (x, y), np.array(families)

    fit, calibration, selection = [
        replay(block, seed, 16)[0]
        for block, seed in zip(development_blocks(val.frame), seeds[:3])
    ]
    # Same raw logistic specification for both arms. Pool the first two
    # blocks since neither arm fits a separate probability transform.
    pooled = tuple(pd.concat(parts, ignore_index=True) for parts in zip(fit, calibration))
    base = ["rolling_mae", "late_mae", "absolute_bias", "late_bias", "tail"]
    locked = {}
    for name, cols in [("current", base), ("temporal", list(pooled[0].columns))]:
        model, cutoff = fit_locked((pooled[0][cols], pooled[1]), (selection[0][cols], selection[1]))
        locked[name] = model, cutoff, cols
        print("locked", name, cutoff, flush=True)
    print("weather limit", limit, flush=True)
    audit = {}
    (x, y), families = replay(test.frame.iloc[:13*SIZE], seeds[3], 8, audit)
    for name, (model, cutoff, cols) in locked.items():
        p = model.predict_proba(x[cols])[:, 1]
        for group, mask in [("all", np.ones(len(y), bool)), ("gradual", families == "gradual")]:
            print(name, group, int(mask.sum()), int(y[mask].sum()),
                  json.dumps(summarize(y[mask], p[mask], cutoff), allow_nan=False))
    print(json.dumps(audit, allow_nan=False))

    # Additional draws for the fixed warning rule only. Keep the original
    # comparator window IDs so a shared failure isn't credited to the shift.
    block = test.frame.iloc[:13*SIZE]
    matched = set(audit["normal"]["target_windows"])
    for seed in (41, 42):
        print("demand seed", seed)
        demand_ramps(block, predict, baseline, cfg["risk"], locked, matched, seed)
    checks = []
    for name, frame in episodes(block, np.random.SeedSequence(40), 32):
        if not name.startswith("gradual-"):
            continue
        current = frame.iloc[SIZE:]
        z = residual_windows(current.cnt, predict(frame).iloc[SIZE:])
        _, labels = next_window(z, baseline, cfg["risk"])
        checks.append(warning(current, block.iloc[SIZE:], labels, limit))
    delays = [c["delay_hours"] for c in checks if c["detected"]]
    print("additional gradual draws", len(checks), "detected", len(delays),
          "median delay hours", float(np.median(delays)) if delays else None,
          "false", sum(c["false"] for c in checks), "clean", sum(c["clean"] for c in checks),
          "additional failures", sum(len(set(c["target_windows"]) - matched) for c in checks))
    print("new weather failure episodes", [c for c in checks if set(c["target_windows"]) - matched])


if __name__ == "__main__":
    with threadpool_limits(limits=2):
        run()

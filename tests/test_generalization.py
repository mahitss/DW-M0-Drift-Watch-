"""Calibration isolation, scenario timing and detector portability."""

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from src.data.second_dataset import COLUMNS, evaluate, load_halves
from src.risk.model_b import expanded_episodes, metrics, operating_points, select_threshold


def test_calibration_only():
    class Predictor:
        def predict_proba(self, x):
            assert x.index.max() < 6  # any access to holdout rows fails
            return np.column_stack((1 - x.score, x.score))

    x = pd.DataFrame({"score": [.2, .1, .35, .45, .4, .8, .99, .01]})
    labels = pd.Series([0, 0, 0, 0, 1, 1, 0, 1])
    cutoff = operating_points({"model": Predictor()}, x.iloc[:6], labels.iloc[:6])
    assert cutoff == {"model": .4}
    assert metrics(labels.iloc[:6], x.score.iloc[:6].to_numpy(), .4)["false_alarm_rate"] == .25
    # These held-out outcomes disagree strongly with calibration.
    held = metrics(labels.iloc[6:], x.score.iloc[6:].to_numpy(), cutoff["model"])
    assert held["false_alarm_rate"] == 1 and held["recall"] == 0
    x.loc[6:, "score"] = [0, 1]
    assert operating_points({"model": Predictor()}, x.iloc[:6], labels.iloc[:6]) == cutoff


def test_threshold_ties_and_invalid_inputs():
    assert select_threshold(pd.Series([0, 0, 1]), np.array([.1, .3, .9]), .5) == .9
    with pytest.raises(ValueError):
        select_threshold(pd.Series([1, 1]), np.array([.1, .3]))
    with pytest.raises(ValueError):
        select_threshold(pd.Series([0, 1]), np.array([.1, np.nan]))


def test_episodes_reproducible_with_clean_warmup():
    base = pd.DataFrame(dict(hr=np.arange(1000) % 24, cnt=10, hum=.5, temp=.5))
    first = dict(expanded_episodes(base, 200, np.random.SeedSequence(42), 2))
    second = dict(expanded_episodes(base, 200, np.random.SeedSequence(42), 2))
    assert len(first) == 9
    for name, frame in first.items():
        pd.testing.assert_frame_equal(frame.iloc[:200], base.iloc[:200])
        pd.testing.assert_frame_equal(frame, second[name])
    assert not first["concept-0"].equals(first["concept-1"])
    pd.testing.assert_frame_equal(first["normal"], base)


def test_digit_schema():
    left, right = load_halves()
    assert len(left) + len(right) == 1797
    assert left.index.intersection(right.index).empty
    for frame in (left, right):
        assert tuple(frame) == COLUMNS
        assert ((frame >= 0) & (frame <= 1)).all().all()


def test_cross_dataset_controls():
    results = evaluate(yaml.safe_load(Path("configs/config.yaml").read_text()))
    assert results["random_half"]["status"] == "NO_DRIFT"
    assert results["single"]["status"] == results["multi"]["status"] == "DRIFT"
    assert results["single"]["flags"] == list(COLUMNS[:1])
    assert results["multi"]["flags"] == list(COLUMNS[:3])
    assert results["small"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert results["small"]["tested"] == 0
    absent = results["missing"]
    assert absent["missing_upper_left"] == pytest.approx(90 / absent["rows"])
    assert absent["scored"] == absent["rows"] - 90
    assert results["multi"]["anomaly_rate"] > results["random_half"]["anomaly_rate"]


def test_drift_detector_has_no_bike_column_literals():
    names = set("instant dteday season yr mnth hr holiday weekday workingday weathersit "
                "temp atemp hum windspeed casual registered cnt".split())
    tree = ast.parse(Path("src/drift/detectors.py").read_text(encoding="utf-8"))
    assert not names.intersection(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant))

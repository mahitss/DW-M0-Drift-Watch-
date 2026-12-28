from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.anomaly.detector import fit_anomaly_detector
from src.monitoring.features import WEATHER, monitoring_windows


def test_point_in_time_and_unlabeled():
    config = yaml.safe_load(Path("configs/config.yaml").read_text())
    ts = pd.date_range("2011-01-01", periods=600, freq="h")
    raw = pd.DataFrame(np.random.default_rng(42).random((600, 4)), columns=WEATHER)
    raw = raw.assign(hr=ts.hour, dteday=ts.strftime("%Y-%m-%d"), season=1, weathersit=1,
                     workingday=0, cnt=40)
    ref, current = raw.iloc[:200], raw.iloc[200:].copy()
    model = fit_anomaly_detector(ref[WEATHER])
    preds = pd.Series(35., index=raw.index)

    def generate(frame, labeled):
        return monitoring_windows(frame, preds.loc[frame.index], ref, preds.loc[ref.index],
                                  model, config, labeled)

    original = generate(current, True)
    unlabeled = generate(current.drop(columns="cnt"), False)
    pd.testing.assert_frame_equal(unlabeled, original.drop(columns=["rolling_mae", "error_slope"]))
    assert original.rolling_mae.tolist() == [5., 5.]
    assert np.isnan(original.error_slope.iloc[0])
    current.loc[400:, ["cnt", "temp"]] = [1000, .01]
    preds.loc[400:] = 5
    changed = generate(current, True)
    pd.testing.assert_frame_equal(original.iloc[:1], changed.iloc[:1])
    assert changed.error_slope.iloc[1] == 990
    current.loc[200, "cnt"] = np.nan
    assert np.isnan(generate(current, True).rolling_mae.iloc[0])

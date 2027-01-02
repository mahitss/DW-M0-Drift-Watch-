"""Causal boundaries for the DW-M040 offline replay."""
import numpy as np
import pandas as pd
import pytest

from src.risk.temporal_study import fit_locked, temporal_windows, trend, warning


def observations():
    t = pd.date_range("2012-01-01", periods=800, freq="h")
    return pd.DataFrame(dict(dteday=t.strftime("%Y-%m-%d"), hr=t.hour, cnt=10,
                             temp=.5, atemp=.5))


def test_future_changes_cannot_affect_current_features_or_warning():
    frame = observations()
    pred = pd.Series(10., index=frame.index)
    before = temporal_windows(frame, pred)
    frame.loc[400:, ["cnt", "temp"]] = [80, .1]
    after = temporal_windows(frame, pred)
    pd.testing.assert_frame_equal(before.iloc[:2], after.iloc[:2])
    assert after.rolling_mae_change.tolist() == [0, 0, 70, 0]
    assert after.rolling_mae_mean.iloc[3] == pytest.approx(140/3)
    assert trend(frame).iloc[199:400].eq(0).all()
    assert temporal_windows(frame.iloc[400:], pred.iloc[400:]).rolling_mae_change.iloc[0] == 0
    with pytest.raises(ValueError):
        temporal_windows(frame, pred[::-1])


def test_warning_clock_measures_start_and_penalizes_late_detection():
    clean = observations()
    shifted = clean.copy()
    shifted.loc[300:, "temp"] = .1
    early = warning(shifted, clean, [0, 1, 0], .01)
    assert early["lead_hours"] == 100 and early["delay_hours"] == 0
    assert warning(shifted, clean, [1, 0, 0], .01)["lead_hours"] == -100
    assert not warning(clean, clean, [1, 0, 0], .01)["detected"]
    assert "lead_hours" not in warning(shifted, clean, [0, 0, 0], .01)


def test_selection_does_not_fit_scaler_or_classifier():
    x = pd.DataFrame({"mae": np.arange(20)})
    y = pd.Series([0]*10 + [1]*10)
    model, cutoff = fit_locked((x, y), (x + 2, y))
    assert model[0].mean_[0] == 9.5
    scores = model.predict_proba(x + 2)[:, 1]
    assert (scores[y == 0] >= cutoff).mean() <= .25


def test_hourly_watch_needs_sustained_growth_and_ignores_future():
    from src.risk.temporal_study import rising_error

    policy = dict(alpha=.25, delta=10)
    errors = pd.Series([10.]*100 + [80.]*100)
    result = rising_error(errors, 30., policy)
    assert result.idxmax() == 128
    assert not result.iloc[-1]
    pd.testing.assert_series_equal(result.iloc[:140], rising_error(errors.iloc[:140], 30., policy))
    assert not rising_error(pd.Series([60.]*200), 30., policy).any()

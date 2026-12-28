import numpy as np
import pandas as pd
import pytest

from src.features.engineer import RAW, build_features
from src.models.train_model_a import candidates


@pytest.fixture
def frame():
    stamps = pd.date_range("2011-01-01", periods=200, freq="h")
    df = pd.DataFrame({name: np.ones(len(stamps)) for name in RAW})
    return df.assign(dteday=stamps.strftime("%Y-%m-%d"), hr=stamps.hour,
                     weekday=(stamps.weekday + 1) % 7, mnth=stamps.month,
                     instant=1, casual=1, registered=2, cnt=np.arange(len(df)))


def test_calendar(frame):
    x = build_features(frame)
    assert (x[["hr_sin", "hr_cos", "mnth_sin", "mnth_cos"]].abs() <= 1).all().all()
    assert x.loc[[0, 24, 48], "is_weekend"].tolist() == [1, 1, 0]


@pytest.mark.parametrize("lag", [1, 24, 168])
def test_exact_offset(frame, lag):
    x = build_features(frame.drop(index=10))
    assert pd.isna(x.loc[10 + lag, f"lag_{lag}h"])
    assert x.loc[11 + lag, f"lag_{lag}h"] == 11


@pytest.mark.parametrize("lagged", [False, True])
def test_no_leakage(frame, lagged):
    x = build_features(frame, lagged)
    assert not set(x).intersection({"instant", "casual", "registered", "cnt"})
    frame.loc[175:, "cnt"] = 99999
    pd.testing.assert_frame_equal(x.loc[:175], build_features(frame, lagged).loc[:175])
    if not lagged:
        pd.testing.assert_frame_equal(x, build_features(frame.drop(columns="cnt"), False))


def test_train_only(frame):
    train = frame.iloc[:180]
    x = build_features(train)
    ridge = candidates(42, True)["Ridge"].fit(x, train.cnt)
    future = build_features(frame.assign(temp=10000)).iloc[180:]
    ridge.predict(future)
    np.testing.assert_allclose(ridge[0].statistics_, x.median())
    np.testing.assert_allclose(ridge[1].mean_, x.fillna(x.median()).mean())


@pytest.mark.parametrize("lag", [24, 168])
def test_seasonal(frame, lag):
    x = build_features(frame)
    model = candidates(42, True)[f"Seasonal {lag}h"].fit(x.iloc[:180], frame.cnt.iloc[:180])
    np.testing.assert_array_equal(model.predict(x.iloc[180:]), frame.cnt.iloc[180-lag:200-lag])

from itertools import combinations

import pandas as pd
import pytest

from src.data.split import chronological_split
from src.data.validate import missing_hours


@pytest.fixture
def df():
    times = pd.date_range("2011-01-01 18:00", periods=20, freq="h")
    return pd.DataFrame({"dteday": times.strftime("%Y-%m-%d"), "hr": times.hour})


def test_split(df):
    parts = chronological_split(df, .7, .15, .15)
    assert [p.rows for p in parts] == [14, 3, 3]
    pd.testing.assert_frame_equal(pd.concat([p.frame for p in parts]), df)
    for a, b in combinations(parts, 2):
        assert a.end < b.start
        assert a.frame.index.intersection(b.frame.index).empty
    assert parts[0].end == pd.Timestamp("2011-01-02 07:00")


def test_remainder(df):
    assert [p.rows for p in chronological_split(df.iloc[:19], .7, .15, .15)] == [13, 2, 4]


@pytest.mark.parametrize("ratios", [(.7, .15, .2), (.5, .5, 0), (-.1, .5, .6)])
def test_invalid_ratios(df, ratios):
    with pytest.raises(ValueError, match="Ratios"):
        chronological_split(df, *ratios)


@pytest.mark.parametrize("size", [0, 1, 2, 6])
def test_short(df, size):
    with pytest.raises(ValueError):
        chronological_split(df.iloc[:size], .7, .15, .15)


def test_reversed(df):
    with pytest.raises(ValueError, match="chronological"):
        chronological_split(df.iloc[::-1], .7, .15, .15)


def test_timestamp_tie(df):
    df.loc[14] = df.loc[13]
    with pytest.raises(ValueError, match="unique"):
        chronological_split(df, .7, .15, .15)


def test_repeated_index(df):
    with pytest.raises(ValueError, match="unique"):
        chronological_split(df.set_index("dteday", drop=False), .7, .15, .15)


def test_gaps(df):
    gaps = missing_hours(df.drop(index=1))
    assert len(gaps) == 731 * 24 - 19
    assert pd.Timestamp("2011-01-01 19:00") in gaps
    assert gaps[0] == pd.Timestamp("2011-01-01")
    assert gaps[-1] == pd.Timestamp("2012-12-31 23:00")

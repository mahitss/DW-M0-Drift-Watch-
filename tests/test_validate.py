from pathlib import Path

import pandas as pd
import pytest
import yaml

from src.data import validate

CONFIG = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
DATA = CONFIG["data"]
SCHEMA = {"dteday": "string", "hr": "integer", "cnt": "integer"}


@pytest.fixture
def frame():
    return pd.DataFrame({
        "dteday": ["2011-01-01", "2011-01-01", "2011-01-02"],
        "hr": [22, 23, 0],
        "cnt": [10, 12, 4],
    })


def test_valid(frame):
    original = frame.copy()
    validate.validate_schema(frame, SCHEMA)
    validate.validate_chronology(frame, *DATA["timestamp_cols"])
    validate.validate_features(["hr"], DATA["leakage_exclusions"])
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("name", ["instant", "casual", "registered"])
def test_leakage(name):
    with pytest.raises(ValueError, match=name):
        validate.validate_features(["hr", name], DATA["leakage_exclusions"])


def test_missing_column(frame):
    with pytest.raises(ValueError, match="cnt"):
        validate.validate_schema(frame.drop(columns="cnt"), SCHEMA)


def test_wrong_type(frame):
    with pytest.raises(TypeError, match="hr"):
        validate.validate_schema(frame.astype({"hr": str}), SCHEMA)


def test_quality_counts(frame):
    frame.loc[0, "cnt"] = None
    repeated = frame.iloc[[0, 1, 2, 0, 0]]
    assert validate.missing_counts(repeated) == {"dteday": 0, "hr": 0, "cnt": 3}
    assert validate.duplicate_count(repeated) == 2


@pytest.mark.parametrize("order", [[1, 0, 2], [2, 0, 1]])
def test_out_of_order(frame, order):
    with pytest.raises(ValueError, match="chronological"):
        validate.validate_chronology(frame.iloc[order], *DATA["timestamp_cols"])


@pytest.mark.parametrize("hour", [-1, 24, 1.5, None])
def test_invalid_hour(frame, hour):
    with pytest.raises(ValueError):
        validate.validate_chronology(frame.assign(hr=hour), *DATA["timestamp_cols"])


def test_invalid_day(frame):
    with pytest.raises(ValueError):
        validate.validate_chronology(frame.assign(dteday="2011-02-30"), "dteday", "hr")


def test_empty(frame):
    empty = frame.iloc[:0]
    with pytest.raises(ValueError, match="Empty"):
        validate.validate_schema(empty, SCHEMA)
    with pytest.raises(ValueError, match="Empty"):
        validate.validate_chronology(empty, *DATA["timestamp_cols"])

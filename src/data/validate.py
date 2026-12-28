"""Side-effect-free checks for hourly bike demand data."""

from collections.abc import Iterable, Mapping

import pandas as pd
from pandas.api.types import infer_dtype, is_datetime64_any_dtype, is_integer_dtype


def _check_frame(frame: pd.DataFrame) -> None:
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("Expected a pandas DataFrame")
    if frame.empty:
        raise ValueError("Empty DataFrame")
    if not frame.columns.is_unique:
        raise ValueError("Duplicate column names")


def validate_schema(frame: pd.DataFrame, required: Mapping[str, str]) -> None:
    """Require columns with pandas logical types such as string or integer."""
    _check_frame(frame)
    if not required:
        raise ValueError("Required schema is empty")
    missing = set(required).difference(frame.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    for name, expected in required.items():
        actual = infer_dtype(frame[name], skipna=True)
        if actual != expected:
            raise TypeError(f"{name}: expected {expected}, got {actual}")


def validate_features(features: Iterable[str], exclusions: Iterable[str]) -> None:
    """Reject feature names in the configured leakage exclusions."""
    if isinstance(features, str) or isinstance(exclusions, str):
        raise TypeError("Supply collections of column names")
    names, blocked = set(features), set(exclusions)
    if not names or not blocked:
        raise ValueError("Features and exclusions must be nonempty")
    if any(not isinstance(x, str) or not x or x.strip() != x for x in names | blocked):
        raise TypeError("Expected nonempty, trimmed column names")
    leakage = names & blocked
    if leakage:
        raise ValueError(f"Leakage columns: {sorted(leakage)}")


def missing_counts(frame: pd.DataFrame) -> dict[str, int]:
    """Count nulls in each column, including zero counts."""
    _check_frame(frame)
    return frame.isna().sum().to_dict()


def duplicate_count(frame: pd.DataFrame) -> int:
    """Count repeated full rows after their first occurrence, ignoring index."""
    _check_frame(frame)
    return int(frame.duplicated().sum())


def validate_chronology(frame: pd.DataFrame, date_col: str, hour_col: str) -> None:
    """Require nondecreasing calendar day and integer hour pairs. Ties are allowed."""
    _check_frame(frame)
    if date_col == hour_col or not {date_col, hour_col}.issubset(frame.columns):
        raise ValueError("Expected distinct date and hour columns")
    dates, hours = frame[date_col], frame[hour_col]
    if dates.isna().any() or hours.isna().any():
        raise ValueError("Missing timestamp")
    if not is_integer_dtype(hours) or not hours.between(0, 23).all():
        raise ValueError("Expected integer hours from 0 to 23")
    if not is_datetime64_any_dtype(dates) and infer_dtype(dates) not in {"string", "date"}:
        raise TypeError("Expected calendar dates")
    days = pd.to_datetime(dates, format="%Y-%m-%d", errors="raise")
    if days.isna().any() or not days.eq(days.dt.normalize()).all():
        raise ValueError("Expected dates without a time component")
    if not pd.MultiIndex.from_arrays([days, hours]).is_monotonic_increasing:
        raise ValueError("Rows are out of chronological order")


def hourly_timestamps(frame: pd.DataFrame) -> pd.DatetimeIndex:
    """Build ordered hourly labels without sorting or changing the source."""
    validate_chronology(frame, "dteday", "hr")
    days = pd.to_datetime(frame["dteday"], format="%Y-%m-%d")
    return pd.DatetimeIndex(days + pd.to_timedelta(frame["hr"], unit="h"))


def missing_hours(frame: pd.DataFrame) -> pd.DatetimeIndex:
    """Return every absent UCI calendar slot, including either timeline edge."""
    observed = hourly_timestamps(frame)
    expected = pd.date_range("2011-01-01", "2012-12-31 23:00", freq="h")
    if observed[0] < expected[0] or observed[-1] > expected[-1]:
        raise ValueError("Expected observations within 2011-2012")
    return expected.difference(observed)

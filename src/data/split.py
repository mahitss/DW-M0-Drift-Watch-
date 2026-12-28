"""Chronological, row-based partitions with inclusive time boundaries."""

from dataclasses import dataclass
from math import isclose

import pandas as pd

from .validate import hourly_timestamps


@dataclass(frozen=True)
class Partition:
    frame: pd.DataFrame
    start: pd.Timestamp
    end: pd.Timestamp
    rows: int


def chronological_split(
    df: pd.DataFrame, train_ratio: float, val_ratio: float, test_ratio: float
) -> tuple[Partition, Partition, Partition]:
    """Floor train and validation sizes independently, assigning the rest to test."""
    ratios = train_ratio, val_ratio, test_ratio
    if not all(0 < r < 1 for r in ratios) or not isclose(sum(ratios), 1.0):
        raise ValueError("Ratios must be positive and sum to one")
    stamps = hourly_timestamps(df)
    if not stamps.is_unique or not df.index.is_unique:
        raise ValueError("Timestamps and index labels must be unique")
    first = int(len(df) * train_ratio)
    second = first + int(len(df) * val_ratio)
    if not 0 < first < second < len(df):
        raise ValueError("Too few rows for three nonempty partitions")

    def partition(left: int, right: int) -> Partition:
        return Partition(df.iloc[left:right].copy(), stamps[left], stamps[right - 1], right - left)

    return partition(0, first), partition(first, second), partition(second, len(df))

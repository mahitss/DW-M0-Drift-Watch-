"""Calendar, weather and strictly historical hourly demand features."""

import numpy as np
import pandas as pd

from src.data.validate import hourly_timestamps, validate_features

RAW = ("yr", "season", "holiday", "workingday", "weathersit", "temp", "atemp", "hum", "windspeed")
OFFSETS = (1, 24, 168)
BLOCKED = ("instant", "casual", "registered", "cnt")


def build_features(df: pd.DataFrame, include_lags: bool = True) -> pd.DataFrame:
    """Pass chronological history through the last query row, then select query rows.

    A query's own count may be missing. Only exact earlier labels are retrieved.
    UCI weekday codes 0 and 6 denote Sunday and Saturday.
    """
    stamps = hourly_timestamps(df)
    if not stamps.is_unique:
        raise ValueError("Ambiguous duplicate timestamps")
    features = df.loc[:, list(RAW)].copy()
    features["is_weekend"] = df["weekday"].isin([0, 6]).astype(int)
    for name, period in (("hr", 24), ("mnth", 12)):
        angle = 2 * np.pi * df[name] / period
        features[f"{name}_sin"] = np.sin(angle)
        features[f"{name}_cos"] = np.cos(angle)
    if include_lags:
        counts = pd.Series(df["cnt"].to_numpy(), index=stamps)
        for hours in OFFSETS:
            prior = stamps - pd.Timedelta(hours=hours)
            features[f"lag_{hours}h"] = counts.reindex(prior).to_numpy()
    validate_features(features.columns, BLOCKED)
    return features

"""Local attribution on the actual calibrated probability scale."""

import pandas as pd

from src.risk.calibration import CalibratedRisk


def explain_risk(model: CalibratedRisk, row: pd.DataFrame) -> pd.Series:
    """Replace each feature with its training median and measure probability loss.

    Signed one-feature perturbations need not add up for interacting features.
    """
    if len(row) != 1:
        raise ValueError("Expected one monitoring vector")
    variants = pd.concat([row] * len(row.columns), ignore_index=True)
    for i, name in enumerate(row.columns):
        variants.loc[i, name] = model.background[name]
    effects = model.predict_proba(row)[0, 1] - model.predict_proba(variants)[:, 1]
    return pd.Series(effects, index=row.columns).sort_values(key=abs, ascending=False)

"""Serializable sigmoid calibration on a separate chronological block."""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline


class CalibratedRisk:
    """Keep the base model frozen and calibrate its scores on later scenarios."""

    def __init__(self, model: Pipeline, train: pd.DataFrame, y: pd.Series,
                 calibration: pd.DataFrame, labels: pd.Series) -> None:
        if y.nunique() != 2:
            raise ValueError("Training requires both failure classes")
        self.model = model.fit(train, y)
        self.background = train.median().fillna(0)
        self.calibrator = None
        if labels.nunique() == 2:
            self.calibrator = LogisticRegression().fit(self._score(calibration), labels)

    def _score(self, x: pd.DataFrame) -> np.ndarray:
        if hasattr(self.model, "decision_function"):
            return self.model.decision_function(x).reshape(-1, 1)
        return self.model.predict_proba(x)[:, 1:2]

    def predict_proba(self, x: pd.DataFrame) -> np.ndarray:
        """Return columns for nonfailure and failure, falling back if uncalibrated."""
        if self.calibrator is None:
            return self.model.predict_proba(x)
        return self.calibrator.predict_proba(self._score(x))

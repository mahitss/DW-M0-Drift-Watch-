"""Serializable seasonal persistence estimator."""

import numpy as np
from sklearn.base import BaseEstimator, RegressorMixin


class SeasonalNaive(RegressorMixin, BaseEstimator):
    """Return the selected, imputed historical count unchanged."""

    def fit(self, X: np.ndarray, y: np.ndarray) -> "SeasonalNaive":
        self.n_features_in_ = X.shape[1]
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        return X[:, 0]

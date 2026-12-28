import joblib
import numpy as np
import pandas as pd
import pytest

from src.explainability.explain import explain_risk
from src.risk.model_b import fit_models, metrics, next_window


@pytest.mark.parametrize("baseline,boundary", [(20, 30), (80, 100)])
def test_strict_future_target(baseline, boundary):
    z = pd.DataFrame({"rolling_mae": [0, boundary, boundary + 1, np.nan], "status": "NO_DRIFT"})
    x, y = next_window(z, baseline, {"alpha": .25, "delta": 10})
    assert list(x.index) == [0, 1]
    assert y.tolist() == [0, 1]
    assert x.rolling_mae.tolist() == [0, boundary]


def test_probabilities_and_effects(tmp_path):
    x = pd.DataFrame(np.random.default_rng(42).normal(size=(250, 2)), columns=["a", "b"])
    y = (x.a > 0).astype(int)
    models = fit_models(x.iloc[:150], y.iloc[:150], x.iloc[150:200], y.iloc[150:200])
    for model in models.values():
        assert model.calibrator is not None
        joblib.dump(model, tmp_path / "model.joblib")
        restored = joblib.load(tmp_path / "model.joblib")
        p = restored.predict_proba(x.iloc[200:])[:, 1]
        assert np.isfinite(p).all() and ((p >= 0) & (p <= 1)).all()
        row = x.iloc[[200]].copy()
        effects = explain_risk(restored, row)
        row["a"] = model.background.a
        assert effects.a == pytest.approx(p[0] - model.predict_proba(row)[0, 1])
        assert abs(effects.a) > 0


@pytest.mark.parametrize("label", [0, 1])
def test_single_class_metrics(label):
    report = metrics(pd.Series([label] * 3), np.array([.1, .4, .7]))
    assert report["pr_auc"] is report["roc_auc"] is None
    assert np.isfinite(report["brier"])

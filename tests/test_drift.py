import numpy as np
import pandas as pd
import pytest

from src.drift.detectors import (benjamini_hochberg_fdr, chi_square_test, evaluate_feature_drift,
                                 js_divergence, population_stability_index)
from src.drift.streaming import ResidualMonitor

POLICY = {"drift_policy": {"min_sample_size": 200, "fdr_alpha": .05}}


@pytest.fixture
def ref():
    return pd.DataFrame({"x": np.linspace(0, 1, 1000), "c": ["a", "b"] * 500})


def batch(ref, current):
    return evaluate_feature_drift(ref, current, ["x"], ["c"], POLICY)


def test_bh():
    q, flags = benjamini_hochberg_fdr([.04, .001, .03, .8])
    np.testing.assert_allclose(q, [.04 * 4/3, .004, .04 * 4/3, .8])
    assert flags.tolist() == [False, True, False, False]


def test_identical(ref):
    report = batch(ref, ref.copy())
    assert report["status"] == "NO_DRIFT"
    for row in report["features"].values():
        assert row["q_value"] == 1 and not row["drift"]
        assert row["psi"] == row["js"] == 0


def test_gradual_and_sudden(ref):
    rows = []
    for delta in [0, .1, .3, .5, 2]:
        report = batch(ref, ref.assign(x=ref.x + delta))
        rows.append(report["features"]["x"])
    for key in ["statistic", "psi", "js", "wasserstein"]:
        assert (np.diff([r[key] for r in rows]) > 0).all()
    assert rows[-1]["drift"] and rows[-1]["q_value"] <= .05
    assert report["summary"]["flagged"] == 1


def test_unseen(ref):
    row = batch(ref, ref.assign(c="new"))["features"]["c"]
    assert row["drift"] and row["js"] == pytest.approx(1)
    assert chi_square_test(["same"], ["same"]) == (0, 1)


@pytest.mark.parametrize("levels", [["a"], ["a", "b"], ["a", "b", "new"]])
def test_shared_category_table(monkeypatch, levels):
    from src.drift import detectors

    ref = pd.DataFrame({"c": ["a"] * 300})
    current = pd.DataFrame({"c": levels * 200 + [None]})
    a, b = ref.c, current.c.dropna()
    expected = (chi_square_test(a, b),
                population_stability_index(a, b, categorical=True),
                js_divergence(a, b, categorical=True))
    calls = []
    original = detectors._counts

    def counted(left, right):
        calls.append((len(left), len(right)))
        return original(left, right)

    monkeypatch.setattr(detectors, "_counts", counted)
    row = evaluate_feature_drift(ref, current, [], ["c"], POLICY)["features"]["c"]
    assert calls == [(len(a), len(b))]
    assert ((row["statistic"], row["p_value"]), row["psi"], row["js"]) == expected


def test_constant_and_symmetry():
    a, b = np.zeros(400), np.ones(300)
    assert population_stability_index(a, b) > 0
    assert js_divergence(a, b) == pytest.approx(js_divergence(b, a))


def test_size(ref):
    assert batch(ref, ref.iloc[:199])["status"] == "INSUFFICIENT_EVIDENCE"
    assert batch(ref.iloc[:199], ref)["status"] == "INSUFFICIENT_EVIDENCE"
    assert batch(ref, ref.iloc[:200])["summary"]["tested"] == 2
    row = batch(ref, ref.assign(x=np.nan))["features"]["x"]
    assert row["status"] == "INSUFFICIENT_EVIDENCE"
    assert row["q_value"] is row["drift"] is None


def test_stream():
    monitor = ResidualMonitor(window=20)
    results = [monitor.update(x) for x in [0] * 40 + [10] * 20]
    assert results[19] is None and results[39] is False and results[59] is True
    with pytest.raises(ValueError):
        monitor.update(np.nan)

import numpy as np
import pandas as pd
import pytest

from src.risk import shadow_study as study
from src.risk.model_b import next_window


def test_disjoint_development_blocks():
    blocks = study.development_blocks(pd.DataFrame({"row": range(2606)}))
    assert [(b.index.min(), b.index.max()) for b in blocks] == [
        (200, 999), (1000, 1799), (1800, 2599)]
    with pytest.raises(ValueError):
        study.development_blocks(blocks[0])


def test_episodes_reproducible_and_preserve_warmup():
    frame = pd.DataFrame(dict(hr=np.arange(800) % 24, cnt=100, hum=.5, temp=.35))
    def draws():
        return dict(study.episodes(frame, np.random.SeedSequence(38), 2))

    a, b = draws(), draws()
    assert len(a) == 15
    for name, episode in a.items():
        pd.testing.assert_frame_equal(episode, b[name])
        pd.testing.assert_frame_equal(episode.iloc[:200], frame.iloc[:200])
    assert (a["contraction-0"].cnt < 100).any()
    assert (a["surge-0"].cnt > 100).any()
    assert (frame.cnt == 100).all()


def test_future_observations_change_label_only():
    pred = pd.Series(np.zeros(600))
    actual = pred.copy()
    policy = dict(alpha=.25, delta=10)
    def pairs():
        return next_window(study.residual_windows(actual, pred), 30, policy)

    x, y = pairs()
    actual.iloc[200:400] = 80
    changed, labels = pairs()
    pd.testing.assert_frame_equal(x.iloc[:1], changed.iloc[:1])
    assert y.tolist() == [0, 0] and labels.tolist() == [1, 0]
    assert list(labels.index) == [199, 399]
    with pytest.raises(ValueError):
        study.residual_windows(actual, pred.iloc[::-1])


def test_selection_enforces_budget_and_rejects_single_class():
    x = pd.DataFrame({"x": np.arange(60)})
    y = pd.Series([0] * 30 + [1] * 30)
    blocks = [(x + offset, y) for offset in range(3)]
    _, _, model, transform, cutoff = study.choose(*blocks)
    raw = model.predict_proba(blocks[-1][0])[:, 1:]
    p = transform.predict_proba(raw)[:, 1] if transform else raw[:, 0]
    assert (p[y == 0] >= cutoff).mean() <= study.FAR_CAP
    with pytest.raises(ValueError):
        study.choose(*blocks[:2], (x, y * 0))


def test_calibration_bins_include_endpoints():
    result = study.summarize(pd.Series([0, 1]), np.array([0., 1.]), .5)
    assert result["ece5"] == result["brier"] == 0

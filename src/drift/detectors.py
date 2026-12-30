"""Two-sample diagnostics. Only the primary test per feature enters batch BH."""

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike
from scipy import stats
from scipy.special import rel_entr


def _numeric(values: ArrayLike) -> np.ndarray:
    x = np.asarray(values, dtype=float)
    if x.ndim != 1 or not x.size or not np.isfinite(x).all():
        raise ValueError("Expected a nonempty finite numeric vector")
    return x


def ks_test(reference: ArrayLike, current: ArrayLike) -> tuple[float, float]:
    """Two-sided empirical CDF distance and two-sample p-value."""
    result = stats.ks_2samp(_numeric(reference), _numeric(current))
    return float(result.statistic), float(result.pvalue)


def wasserstein_distance(reference: ArrayLike, current: ArrayLike) -> float:
    """First Wasserstein distance in original feature units."""
    return float(stats.wasserstein_distance(_numeric(reference), _numeric(current)))


def _counts(a: ArrayLike, b: ArrayLike) -> np.ndarray:
    left, right = pd.Series(a), pd.Series(b)
    if left.empty or right.empty or left.isna().any() or right.isna().any():
        raise ValueError("Expected nonempty categorical samples without missing values")
    return pd.concat([left.value_counts(), right.value_counts()], axis=1).fillna(0).T.to_numpy()


def chi_square_test(reference: ArrayLike, current: ArrayLike) -> tuple[float, float]:
    """Pearson homogeneity test over the union of categories, including new levels."""
    return _chi_square(_counts(reference, current))


def _chi_square(counts: np.ndarray) -> tuple[float, float]:
    counts = counts[:, counts.sum(axis=0) > 0]
    if counts.shape[1] == 1:
        return 0.0, 1.0
    stat, p, _, _ = stats.chi2_contingency(counts, correction=False)
    return float(stat), float(p)


def _hist(a: np.ndarray, b: np.ndarray, base: np.ndarray, bins: int) -> np.ndarray:
    """Unique interior quantiles, infinite tails, left-closed intervals.

    For tied extremes include both extremes and a cut just above the maximum
    to distinguish a constant reference from values on either side.
    """
    if bins < 2:
        raise ValueError("At least two bins required")
    cuts = np.unique(np.quantile(base, np.arange(1, bins) / bins))
    if cuts[-1] == base.max():
        cuts = np.append(cuts, np.nextafter(cuts[-1], np.inf))
    edges = np.r_[-np.inf, cuts, np.inf]
    return np.array([np.histogram(x, edges)[0] for x in (a, b)])


def population_stability_index(reference: ArrayLike, current: ArrayLike,
                               bins: int = 10, epsilon: float = 1e-6,
                               categorical: bool = False) -> float:
    """PSI on frozen reference quantiles or categories, clipping and renormalizing."""
    if not 0 < epsilon < 1:
        raise ValueError("Invalid epsilon")
    if categorical:
        counts = _counts(reference, current)
    else:
        a = _numeric(reference)
        counts = _hist(a, _numeric(current), a, bins)
    return _psi(counts, epsilon)


def _psi(counts: np.ndarray, epsilon: float) -> float:
    freq = np.maximum(counts / counts.sum(axis=1, keepdims=True), epsilon)
    p, q = freq / freq.sum(axis=1, keepdims=True)
    return float(np.sum((q - p) * np.log(q / p)))


def js_divergence(reference: ArrayLike, current: ArrayLike, bins: int = 10,
                  categorical: bool = False) -> float:
    """Symmetric divergence in bits using pooled quantiles or category union."""
    if categorical:
        counts = _counts(reference, current)
    else:
        a, b = _numeric(reference), _numeric(current)
        counts = _hist(a, b, np.concatenate([a, b]), bins)
    return _js(counts)


def _js(counts: np.ndarray) -> float:
    p, q = counts / counts.sum(axis=1, keepdims=True)
    mid = (p + q) / 2
    value = (rel_entr(p, mid).sum() + rel_entr(q, mid).sum()) / (2 * np.log(2))
    return float(np.clip(value, 0, 1))


def benjamini_hochberg_fdr(p_values: ArrayLike, alpha: float = .05) -> tuple[np.ndarray, np.ndarray]:
    """Return monotone BH adjusted p-values and rejection mask in input order."""
    if not 0 < alpha < 1:
        raise ValueError("Invalid FDR alpha")
    p = np.asarray(p_values, dtype=float)
    if p.ndim != 1 or not ((p >= 0) & (p <= 1)).all():
        raise ValueError("Invalid p-values")
    order = np.argsort(p)
    ranked = p[order] * len(p) / np.arange(1, len(p) + 1)
    q = np.empty_like(p)
    q[order] = np.minimum.accumulate(ranked[::-1])[::-1].clip(max=1)
    return q, q <= alpha


def evaluate_feature_drift(reference_df: pd.DataFrame, current_df: pd.DataFrame,
                           numerical_cols: Sequence[str], categorical_cols: Sequence[str],
                           config: dict[str, Any]) -> dict[str, Any]:
    """Drop nulls per feature and test eligible columns as a single BH family.

    Null fields denote untested or inapplicable statistics. Severity uses JS bits
    for rejected hypotheses and is descriptive, not a second decision rule.
    """
    policy = config.get("drift_policy", config)
    minimum, alpha = policy["min_sample_size"], policy["fdr_alpha"]
    names = [*numerical_cols, *categorical_cols]
    if minimum < 2 or not names or len(set(names)) != len(names):
        raise ValueError("Require distinct features and minimum sample size >= 2")
    features: dict[str, dict[str, Any]] = {}
    tested = []
    for name in names:
        cat = name in categorical_cols
        a, b = (frame[name].dropna().to_numpy() for frame in (reference_df, current_df))
        row = dict.fromkeys(("reference_mean", "reference_std", "current_mean", "current_std",
                             "statistic", "p_value", "q_value", "psi", "js", "wasserstein",
                             "drift", "severity"))
        row.update(reference_n=len(a), current_n=len(b), test="chi_square" if cat else "ks",
                   status="INSUFFICIENT_EVIDENCE")
        features[name] = row
        if min(len(a), len(b)) < minimum:
            continue
        if cat:
            # All categorical diagnostics use exactly the same aligned levels.
            counts = _counts(a, b)
            stat, p = _chi_square(counts)
            row.update(psi=_psi(counts, 1e-6), js=_js(counts))
            expected = np.outer(counts.sum(1), counts.sum(0)) / counts.sum()
            row["sparse_expected"] = bool((expected < 5).any())
        else:
            a, b = _numeric(a), _numeric(b)
            stat, p = ks_test(a, b)
            row.update(reference_mean=float(a.mean()), reference_std=float(a.std(ddof=1)),
                       current_mean=float(b.mean()), current_std=float(b.std(ddof=1)),
                       wasserstein=wasserstein_distance(a, b))
            row.update(psi=population_stability_index(a, b), js=js_divergence(a, b))
        row.update(statistic=stat, p_value=p)
        tested.append(row)

    q, flags = benjamini_hochberg_fdr([r["p_value"] for r in tested], alpha)
    for row, adjusted, flag in zip(tested, q, flags):
        severity = "HIGH" if row["js"] >= .1 else "MODERATE" if row["js"] >= .01 else "LOW"
        row.update(q_value=float(adjusted), drift=bool(flag), severity=severity if flag else "NONE",
                   status="DRIFT" if flag else "NO_DRIFT")
    status = "DRIFT" if flags.any() else "NO_DRIFT"
    if not tested:
        status = "INSUFFICIENT_EVIDENCE"
    elif len(tested) < len(names) and not flags.any():
        status = "PARTIAL"
    return {"status": status, "features": features,
            "summary": {"tested": len(tested), "flagged": int(flags.sum()),
                        "insufficient": len(names) - len(tested), "alpha": alpha}}

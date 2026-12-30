"""Regression checks for the load report's denominators and tail estimates."""
import pytest

from scripts.load_test import summarize


def test_nearest_rank_includes_failed_attempts():
    samples = [(ms, "200") for ms in range(1, 99)]
    samples.extend([(99, "429"), (100, "ReadTimeout")])
    assert summarize(samples[::-1], 20) == {
        "requests": 100, "rps": 5, "error_pct": 2,
        "statuses": {"200": 98, "429": 1, "ReadTimeout": 1},
        "p50_ms": 50, "p95_ms": 95, "p99_ms": 99,
    }


def test_unsampled_route_fails_closed():
    with pytest.raises(RuntimeError, match="Insufficient duration"):
        summarize([], 10)

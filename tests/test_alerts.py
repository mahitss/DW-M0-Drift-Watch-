from pathlib import Path

import pytest
import yaml

from src.alerts.engine import AlertEngine


@pytest.fixture
def engine():
    return AlertEngine(yaml.safe_load(Path("configs/config.yaml").read_text()))


def test_confirmation_and_recovery(engine):
    statuses = ["NO_DRIFT", "DRIFT", "NO_DRIFT", "DRIFT", "DRIFT", "NO_DRIFT", "NO_DRIFT"]
    assert [engine.update(s)["level"] for s in statuses] == [
        "NORMAL", "INFO", "NORMAL", "INFO", "WARNING", "RECOVERY", "NORMAL"]


def test_insufficient_breaks_streak(engine):
    engine.update("DRIFT")
    assert engine.update("INSUFFICIENT_EVIDENCE")["level"] == "INSUFFICIENT_EVIDENCE"
    assert engine.update("DRIFT")["level"] == "INFO"


def test_missing_weather_still_escalates(engine):
    result = engine.update("INSUFFICIENT_EVIDENCE", anomaly_rate=float("nan"), missing_rate=.5)
    assert result["level"] == "CRITICAL"


@pytest.mark.parametrize("kwargs", [{"risk": .9}, {"anomaly_rate": .08}, {"missing_rate": .02}])
def test_persistent_signals(engine, kwargs):
    assert engine.update("NO_DRIFT", **kwargs)["level"] == "INFO"
    assert engine.update("NO_DRIFT", **kwargs)["level"] == "WARNING"


@pytest.mark.parametrize("kwargs", [{"degraded": True}, {"range_error_count": 1},
                                    {"missing_rate": .2}])
def test_critical_override(engine, kwargs):
    assert engine.update("DRIFT", **kwargs)["level"] == "CRITICAL"
    assert engine.update("NO_DRIFT")["level"] == "RECOVERY"

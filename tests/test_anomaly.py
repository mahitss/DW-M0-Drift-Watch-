import numpy as np
import pandas as pd
import pytest

from src.anomaly.detector import fit_anomaly_detector, score_anomalies, validate_data_quality


def test_clean_and_extreme():
    rng = np.random.default_rng(42)
    x = pd.DataFrame(rng.uniform(.25, .75, (1000, 3)), columns=["hum", "temp", "windspeed"])
    quality = validate_data_quality(x)
    assert not any(quality["out_of_range"].values())
    assert not any(quality["missing_rates"].values())
    assert quality["duplicates"] == 0
    model = fit_anomaly_detector(x)
    assert score_anomalies(model, x)["anomaly_rate"] <= .02
    out = score_anomalies(model, x.iloc[:10] * 100)
    assert out["flags"].all() and (out["scores"] > 0).all()


def test_corruption():
    x = pd.DataFrame({"hum": [1.2, None, 1.2], "windspeed": [-1, .1, -1],
                      "hr": [24, 1.5, 24], "weathersit": [5, 1, 5], "temp": [-1, 0, -1]})
    quality = validate_data_quality(x)
    assert quality["out_of_range"] == dict(hum=2, windspeed=2, hr=3, weathersit=2, temp=2)
    assert quality["missing_rates"]["hum"] == pytest.approx(1/3)
    assert quality["duplicates"] == 1
    with pytest.raises(ValueError):
        fit_anomaly_detector(x)


@pytest.mark.parametrize("column,value", [("cnt", 1), ("temp", -1), ("hum", np.inf)])
def test_invalid_training(column, value):
    with pytest.raises(ValueError):
        fit_anomaly_detector(pd.DataFrame({column: [value]}))

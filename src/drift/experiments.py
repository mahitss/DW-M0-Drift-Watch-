"""Reproduce DW-M003 controls without loading validation or test observations."""

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.anomaly.detector import fit_anomaly_detector, score_anomalies, validate_data_quality
from src.drift.detectors import evaluate_feature_drift
from src.features.engineer import build_features

NUM = ["temp", "atemp", "hum", "windspeed"]
CAT = ["season", "weathersit", "workingday"]


def main() -> None:
    """Apply deterministic perturbations to independent copies of the frozen prefix."""
    cfg = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    seed = cfg["project"]["random_seed"]
    raw = pd.read_csv("data/raw/hour.csv", nrows=12165)
    if len(raw) != 12165 or tuple(raw.iloc[-1][["dteday", "hr"]]) != ("2012-05-27", 1):
        raise ValueError("Unexpected training boundary")
    quality = validate_data_quality(raw)
    if any(quality["out_of_range"].values()) or raw.isna().any().any() or quality["duplicates"]:
        raise ValueError("Expected clean raw Train")
    x = build_features(raw, include_lags=False)
    frozen = x.copy()
    model = fit_anomaly_detector(x[NUM], random_state=seed)
    print(f"Train rows={len(x)} missing=0 duplicates=0 range_errors=0")
    print(f"Forest reference flags={score_anomalies(model, x[NUM])['anomaly_rate']:.6f}")

    def compare(label: str, current: pd.DataFrame, ref: pd.DataFrame = x) -> None:
        report = evaluate_feature_drift(ref, current, NUM, CAT, cfg)
        flags = [name for name, row in report["features"].items() if row["drift"]]
        print(f"{label}: {report['status']} tested={report['summary']['tested']} "
              f"flags={','.join(flags) or '-'}")
        if "hum" in flags:
            row = report["features"]["hum"]
            print(f"  hum KS={row['statistic']:.6f} PSI={row['psi']:.6f} "
                  f"JS={row['js']:.6f} W1={row['wasserstein']:.6f} q={row['q_value']:.4g}")

    compare("Identical", x.copy())
    shuffled = x.sample(frac=1, random_state=seed)
    compare("Random halves", shuffled.iloc[6082:], shuffled.iloc[:6082])
    compare("Sudden", x.assign(temp=x.temp * .5, hum=x.hum * .5, weathersit=5))
    for scale in (.95, .8, .6):
        compare(f"Humidity x{scale}", x.assign(hum=x.hum * scale))
    missing = x.copy()
    missing.loc[missing.index[:1000], "hum"] = np.nan
    compare("Missing", missing)
    print(f"  missing humidity rate={validate_data_quality(missing)['missing_rates']['hum']:.6f}")
    compare("Small batch", x.iloc[:199])
    corrupted = x[NUM].copy()
    injected = corrupted.index[:100]
    corrupted.loc[injected, NUM] = [3, 3, -2, 4]
    result = score_anomalies(model, corrupted)
    errors = validate_data_quality(corrupted)["out_of_range"]
    print(f"Outliers: detected={result['flags'].loc[injected].sum()}/100 "
          f"batch_rate={result['anomaly_rate']:.6f} range_errors={errors}")
    pd.testing.assert_frame_equal(x, frozen)


if __name__ == "__main__":
    main()

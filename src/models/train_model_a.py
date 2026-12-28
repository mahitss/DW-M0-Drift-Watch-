"""Select on validation MAE and evaluate the fitted winner once on test."""

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import yaml
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from src.data.split import chronological_split
from src.features.engineer import build_features
from src.models.seasonal import SeasonalNaive

ART = Path("artifacts")
SOURCE = Path("data/raw/hour.csv")
SHA = "e03de4ee4ef4dc376ac6e04bf829673c6269e8eba5c60fa121640fa2f829504f"


def candidates(seed: int, lagged: bool) -> dict[str, Pipeline]:
    """Each candidate owns its fitted preprocessing state."""
    models = {
        "Ridge": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge()),
        "RandomForest": make_pipeline(SimpleImputer(strategy="median"),
                                      RandomForestRegressor(n_estimators=100, min_samples_leaf=2,
                                                            random_state=seed, n_jobs=2)),
        "HistGradientBoosting": make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingRegressor(random_state=seed, early_stopping=False),
        ),
    }
    if not lagged:
        models["Mean"] = make_pipeline(DummyRegressor(strategy="mean"))
    else:
        for h in (24, 168):
            # A single selected column is itself the seasonal prediction.
            selector = ColumnTransformer([("lag", SimpleImputer(strategy="median"), [f"lag_{h}h"])])
            models[f"Seasonal {h}h"] = make_pipeline(selector, SeasonalNaive())
    return models


def scores(y: pd.Series, pred: np.ndarray) -> dict[str, float]:
    return dict(MAE=float(mean_absolute_error(y, pred)),
                RMSE=float(np.sqrt(mean_squared_error(y, pred))),
                R2=float(r2_score(y, pred)),
                WAPE=float(np.abs(y - pred).sum() / y.abs().sum()))


def main() -> None:
    cfg = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SHA:
        raise ValueError("Source differs from the DW-M001.2 snapshot")
    s = cfg["split"]
    train, val, test = chronological_split(pd.read_csv(SOURCE), s["train"], s["val"], s["test"])
    if (train.rows, val.rows, test.rows) != (12165, 2606, 2608):
        raise ValueError("Unexpected split boundaries")
    history = pd.concat([train.frame, val.frame])
    results = {}
    best = float("inf")
    for lagged in (False, True):
        x = build_features(history, include_lags=lagged)
        for name, model in candidates(cfg["project"]["random_seed"], lagged).items():
            label = name + (" + lags" if lagged else " (no lags)")
            model.fit(x.loc[train.frame.index], train.frame["cnt"])
            metrics = scores(val.frame["cnt"], model.predict(x.loc[val.frame.index]))
            results[label] = metrics
            if metrics["MAE"] < best:
                best, winner, fitted, use_lags = metrics["MAE"], label, model, lagged

    # Freeze selection before constructing any test features. No refit.
    xt = build_features(pd.concat([history, test.frame]), use_lags).loc[test.frame.index]
    final = scores(test.frame["cnt"], fitted.predict(xt))
    ART.mkdir(exist_ok=True)
    joblib.dump(fitted, ART / "model_a.joblib")
    record = dict(validation=results, winner=winner, test=final, features=list(xt),
                  sha256=SHA, seed=cfg["project"]["random_seed"], sklearn=sklearn.__version__)
    (ART / "model_a_metrics.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    header = "Model | MAE | RMSE | R2 | WAPE"
    rows = [header, "--- | ---: | ---: | ---: | ---:"]
    for label, metrics in results.items():
        rows.append(" | ".join([label, *map(str, metrics.values())]))
    test_row = " | ".join([winner, *map(str, final.values())])
    table = ["## Validation", "", *rows, "", "## Test", "", *rows[:2], test_row]
    print(*table, sep="\n")
    report = [
        "# Model A | Rolling hourly bike demand", "",
        f"**{winner}** achieved the lowest validation MAE. The same train-only fit",
        "was evaluated once on test. WAPE is total absolute error divided by total",
        "absolute demand (fraction). MAE and RMSE are rentals per hour.", "",
        *table, "", "## Protocol", "",
        f"Run `python -m src.models.train_model_a` with scikit-learn {sklearn.__version__},",
        f"pandas {pd.__version__}, NumPy {np.__version__} and seed {record['seed']}.",
        f"Source SHA-256: {SHA}.",
        f"Chronological rows from [DW-M001.2](DATASET_REPORT.md): {train.rows} train,",
        f"{val.rows} validation, {test.rows} test. No random holdout or refit.", "",
        "Calendar and weather inputs: " + ", ".join(build_features(train.frame, False)) + ".",
        "Lagged regressors add exact counts 1, 24 and 168 calendar hours earlier.",
        "Each seasonal baseline uses only its named offset. The mean ignores inputs.",
        "Missing offsets stay NaN until median imputation fitted on training rows.",
        "Ridge also uses train-only standardization. Forest uses 100 trees and minimum",
        "leaf size 2. Histogram boosting disables early stopping. Optional boosters",
        "were omitted. No instant, casual, registered or current cnt enters X.", "",
        "## Interpretation and limits", "",
        "These are rolling nowcasts using observed same-hour weather and assuming",
        "earlier counts arrive before prediction, including within validation and test.",
        "Weather unavailable at decision time or delayed labels could increase error.",
        "Fixed-origin multi-hour forecasting requires a separate evaluation.",
        "The single chronological holdout cannot establish performance in other years.",
        "The saved pipeline expects engineered columns in the metrics JSON order.", "",
    ]
    Path("docs/MODEL_A_REPORT.md").write_text("\n".join(report), encoding="utf-8")


if __name__ == "__main__":
    with threadpool_limits(limits=2):
        main()

"""Connect stored artifacts and the reusable monitoring pipeline."""

import json
from copy import deepcopy
from functools import cached_property
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml
from fastapi import HTTPException
from threadpoolctl import ThreadpoolController

from src.alerts.engine import AlertEngine
from src.anomaly.detector import fit_anomaly_detector
from src.data.split import chronological_split
from src.data.validate import hourly_timestamps
from src.drift.detectors import evaluate_feature_drift
from src.explainability.explain import explain_risk
from src.features.engineer import build_features
from src.monitoring.features import CATEGORIES, WEATHER, monitoring_windows
from src.risk.model_b import degraded, scenarios

from .schemas import Feature, Health, Model, Request, Risk

ART = Path("artifacts")
CSV = Path("data/raw/hour.csv")


def health(auth_enabled: bool) -> Health:
    files = {name: (ART / f"{name}.joblib").is_file() for name in ("model_a", "model_b")}
    return Health(status="ok" if all(files.values()) and CSV.is_file() else "degraded",
                  dataset=CSV.is_file(), auth_enabled=auth_enabled, **files)


def models() -> list[Model]:
    result = []
    for name in ("model_a", "model_b"):
        path = ART / f"{name}_metrics.json"
        meta = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        status = "available" if meta else "incomplete"
        if not (ART / f"{name}.joblib").is_file():
            status = "missing"
        result.append(Model(name=name, status=status, metadata=meta, experimental=name == "model_b"))
    return result


class Monitor:
    """Cache the immutable reference and trusted local models for one app lifetime."""

    def __init__(self, registry: list[Model]):
        self.cfg = yaml.safe_load(Path("configs/config.yaml").read_text(encoding="utf-8"))
        self.policy = self.cfg["risk"]
        self.baseline = registry[1].metadata.get("baseline")
        # Per app lifetime, at most 5 scenarios x 12 windows x 2 label modes.
        self._replays: dict[tuple[str, int, bool], tuple[dict, dict, list[Feature]]] = {}

    @cached_property
    def partitions(self):
        if not CSV.is_file():
            raise HTTPException(503, "Local UCI data is required")
        s = self.cfg["split"]
        train, _, test = chronological_split(pd.read_csv(CSV), s["train"], s["val"], s["test"])
        # Validation is only used in offline model selection.
        return train, test

    @property
    def training(self):
        return self.partitions[0].frame

    @cached_property
    def reference(self):
        if not CSV.is_file() or not (ART / "model_a.joblib").is_file():
            raise HTTPException(503, "Local UCI data and Model A are required")
        train, test = self.partitions
        a = joblib.load(ART / "model_a.joblib")
        ref = train.frame
        predictions = pd.Series(a.predict(build_features(ref)), index=ref.index)
        return ref, predictions, fit_anomaly_detector(ref[WEATHER]), a, test.frame

    @cached_property
    def model_b(self):
        path = ART / "model_b.joblib"
        return joblib.load(path) if path.is_file() else None

    @cached_property
    def pools(self):
        # Discover native libraries once. Each evaluation still restores limits.
        return ThreadpoolController()

    @cached_property
    def partial_reference(self):
        # Short batches only run drift tests, never feature engineering.
        return pd.read_csv(CSV, nrows=12165, usecols=WEATHER + CATEGORIES)

    def evaluate(self, req: Request, source: str, state: dict) -> tuple[dict, dict, list[Feature]]:
        # record_run holds the writer lock. Only frozen, stateless replays
        # are deterministic. Keep live stream history on the original path.
        if req.scenario and source == req.scenario and not state:
            key = (req.scenario, req.window, req.labeled_mode)
            if key not in self._replays:
                with self.pools.limit(limits=2):
                    self._replays[key] = self._evaluate(req, source, state)
            # insert_run adds created_at. Never share mutable records with callers.
            return deepcopy(self._replays[key])
        with self.pools.limit(limits=2):
            return self._evaluate(req, source, state)

    def _evaluate(self, req: Request, source: str, state: dict):
        size = self.policy["window_size"]
        engine = AlertEngine(self.cfg)
        labeled = req.labeled_mode
        reports = []
        previous = np.nan
        end = None
        if req.scenario:
            ref, rp, forest, a, test = self.reference
            episode = scenarios(test.iloc[:13*size], size, .95)[req.scenario]
            prefix = episode.iloc[:(req.window+1)*size]
            block = prefix.iloc[size:]
            stamps = hourly_timestamps(block)
            predictions = pd.Series(a.predict(build_features(prefix)), index=prefix.index).iloc[size:]
        else:
            block = pd.DataFrame([row.model_dump() for row in req.batch or []])
            engine.active = state.get("active", False)
            engine.streaks = state.get("streaks", {})
            previous = state.get("mae") if state.get("mae") is not None else np.nan
            if len(block):
                stamps = hourly_timestamps(block)
                if state.get("end") and stamps[0] <= pd.Timestamp(state["end"]):
                    raise HTTPException(422, "Batch overlaps earlier data in this stream")
                predictions = block.pop("prediction")
                if len(block) >= size:
                    ref, rp, forest, _, _ = self.reference

        metrics = {}
        if len(block):
            end = stamps[-1].isoformat()
        if len(block) < size:
            status = "INSUFFICIENT_EVIDENCE"
            risk = Risk(status=status, labeled_mode=labeled)
            decision = engine.update(status)
            if len(block) and CSV.is_file():
                reports.append(evaluate_feature_drift(
                    self.partial_reference, block, WEATHER, CATEGORIES, self.cfg))
        else:
            windows = monitoring_windows(block, predictions, ref, rp, forest, self.cfg,
                                         labeled, previous_mae=previous, reports=reports)
            for i, (_, row) in enumerate(windows.iterrows()):
                status = row.status
                vector = windows.iloc[[i]].drop(columns="status")
                final = i == len(windows) - 1
                if final:
                    metrics = {k: float(v) if pd.notna(v) else None for k, v in vector.iloc[0].items()}
                risk = Risk(status="UNAVAILABLE" if labeled else "UNLABELED", labeled_mode=labeled)
                if reports[i]["summary"]["insufficient"]:
                    risk.status = "INSUFFICIENT_EVIDENCE"
                elif labeled and self.model_b is not None:
                    risk = Risk(status="AVAILABLE", labeled_mode=True,
                                probability=float(self.model_b.predict_proba(vector)[0, 1]),
                                # Every probability drives policy, only the final explanation is stored.
                                attributions=explain_risk(self.model_b, vector).to_dict() if final else {})
                failed = labeled and self.baseline is not None and degraded(
                    row.rolling_mae, self.baseline, self.policy)
                decision = engine.update(status, risk=risk.probability, degraded=failed,
                                         anomaly_rate=row.anomaly_rate, missing_rate=row.missing_rate,
                                         range_error_count=row.range_error_count)
        details = [Feature(name=k, **v) for k, v in reports[-1]["features"].items()] if reports else []
        if len(block):
            observed = block.iloc[-size:][WEATHER + CATEGORIES + ["hr"]]
            scored = len(observed[WEATHER].dropna()) if metrics.get("anomaly_rate") is not None else 0
            metrics.update(missing_count=int(observed.isna().sum().sum()),
                           duplicates=int(observed.duplicated().sum()), scored_count=scored,
                           anomaly_count=round(metrics["anomaly_rate"] * scored) if scored else None)
        payload = dict(source=source, window=req.window, end=end, rows=min(size, len(block)),
                       labeled_mode=labeled, status=status, risk=risk.model_dump(),
                       decision=decision, metrics=metrics)
        next_state = dict(active=engine.active, streaks=engine.streaks,
                          end=end or state.get("end"), mae=metrics.get("rolling_mae"))
        return payload, next_state, details

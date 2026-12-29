"""Read the fixed Colab export format without extracting or deserializing models."""
import hashlib
import json
import math
import stat
import zipfile
import zlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MANIFEST = "checksums.json"
COMPARISON = "model_a_gpu_comparison.json"
ATTRIBUTIONS = "model_a_attributions.json"
RISK = "model_b_experimental.json"
REPORTS = {COMPARISON, ATTRIBUTIONS, RISK}
TREE = {"winner_pipeline.joblib"}
MLP = {"mlp_weights.pt", "mlp_preprocessing.joblib"}
ALLOWED = REPORTS | TREE | MLP | {MANIFEST}
MODELS = ("HistGradientBoosting", "XGBoost", "LightGBM", "MLP")
FEATURES = ("yr season holiday workingday weathersit temp atemp hum windspeed is_weekend "
            "hr_sin hr_cos mnth_sin mnth_cos lag_1h lag_24h lag_168h").split()
BOUNDS = {
    "train": dict(start="2011-01-01 00:00:00", end="2012-05-27 01:00:00", rows=12165),
    "validation": dict(start="2012-05-27 02:00:00", end="2012-09-12 15:00:00", rows=2606),
    "test": dict(start="2012-09-12 16:00:00", end="2012-12-31 23:00:00", rows=2608),
}
RELEASE = "2d5de3bc09bfdbddd28b2972f7dc1935bcd4d05f"
DATA_SHA = "e03de4ee4ef4dc376ac6e04bf829673c6269e8eba5c60fa121640fa2f829504f"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Scores(Strict):
    MAE: float = Field(ge=0)
    RMSE: float = Field(ge=0)
    R2: float = Field(le=1)
    WAPE: float = Field(ge=0)


class Effect(Strict):
    SHAP: float
    median_delta: float
    absolute_difference: float = Field(ge=0)


class Explanation(Strict):
    method: Literal["TreeExplainer", "KernelExplainer"]
    validation_index: int = Field(ge=12165, lt=14771)
    prediction: float
    background_prediction: float
    units: Literal["rentals/hour"]
    effects: dict[str, Effect]


def require(condition):
    if not condition:
        raise ValueError("Invalid Colab export")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def read_files(names, open_file):
    require(MANIFEST in names and names <= ALLOWED)

    def read(name, digest=None):
        is_json = name.endswith(".json")
        limit = (2 if is_json else 64) * 1024**2
        h = hashlib.sha256()
        payload = bytearray()
        size = 0
        with open_file(name) as stream:
            while block := stream.read(65536):
                size += len(block)
                require(size <= limit)
                h.update(block)
                if is_json:
                    payload.extend(block)
        require(size and (digest is None or h.hexdigest() == digest))
        if is_json:
            obj = json.loads(payload.decode("utf-8"), object_pairs_hook=unique)
            require(isinstance(obj, dict))
            return obj

    hashes = read(MANIFEST)
    require(set(hashes) == names - {MANIFEST})
    require(set(hashes) in (REPORTS | TREE, REPORTS | MLP))
    reports = {}
    for name, digest in hashes.items():
        require(isinstance(digest, str) and len(digest) == 64)
        reports[name] = read(name, digest)
    return validate(reports)


def validate(reports):
    data = reports[COMPARISON]
    require(data["release"] == RELEASE and data["sha256"] == DATA_SHA)
    require(data["features"] == FEATURES and data["split"] == BOUNDS and data["seed"] == 42)
    require(data["selection"] == "minimum validation MAE, no refit")
    device = data["runtime"]["device"]
    require(device in ("cuda", "cpu"))
    require(isinstance(data["validation"], dict) and set(data["validation"]) == set(MODELS))
    scores = {k: Scores.model_validate(data["validation"][k]) for k in MODELS}
    winner = data["winner"]
    require(winner == min(scores, key=lambda k: scores[k].MAE))
    require(set(reports) == REPORTS | (MLP if winner == "MLP" else TREE))
    require(reports[RISK]["status"] == "EXPERIMENTAL" and reports[RISK]["scope"] == "validation only")
    explanation = Explanation.model_validate(reports[ATTRIBUTIONS])
    require(set(explanation.effects) == set(FEATURES))
    require(winner != "MLP" or explanation.method == "KernelExplainer")
    for effect in explanation.effects.values():
        require(math.isclose(abs(effect.SHAP - effect.median_delta), effect.absolute_difference,
                             abs_tol=1e-7, rel_tol=1e-6))
    total = explanation.background_prediction + math.fsum(e.SHAP for e in explanation.effects.values())
    require(math.isclose(total, explanation.prediction, abs_tol=.002, rel_tol=2e-4))
    test = Scores.model_validate(data["test"])
    candidates = [dict(name=k, validation=scores[k].model_dump(),
                       test=test.model_dump() if k == winner else None)
                  for k in sorted(scores, key=lambda k: scores[k].MAE)]
    return dict(status="VERIFIED", shadow_only=True, device=device, winner=winner,
                candidates=candidates, shap_comparison=explanation.model_dump())


def from_zip(path):
    require(path.is_file() and path.stat().st_size <= 140 * 1024**2)
    with zipfile.ZipFile(path) as archive:
        members = {}
        for item in archive.infolist():
            name = item.filename.removeprefix("colab_gpu/")
            require(name in ALLOWED and item.orig_filename == "colab_gpu/" + name)
            require(name not in members and not item.flag_bits & 1)
            require(stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG))
            require(item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            members[name] = item
        return read_files(set(members), lambda name: archive.open(members[name]))


def load_bundle(path: Path = Path("artifacts/colab_gpu")) -> dict:
    """Verify a notebook directory or its original ZIP. No caller-controlled HTTP paths."""
    empty = dict(shadow_only=True, candidates=[], shap_comparison=None, winner=None, device=None)
    try:
        require(not path.is_symlink())
        if not path.exists():
            return dict(status="UNAVAILABLE", **empty)
        if path.suffix.lower() == ".zip":
            return from_zip(path)
        require(path.is_dir() and path.resolve() == path.absolute())
        entries = list(path.iterdir())
        if not entries:
            return dict(status="UNAVAILABLE", **empty)
        require(all(p.is_file() and not p.is_symlink() and p.name in ALLOWED for p in entries))
        return read_files({p.name for p in entries}, lambda name: (path / name).open("rb"))
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError,
            RuntimeError, zipfile.BadZipFile, zlib.error, EOFError):
        return dict(status="INVALID", **empty)

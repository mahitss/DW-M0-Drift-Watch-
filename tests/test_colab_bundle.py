"""Use synthetic reports and deliberately non-executable checkpoint bytes."""
import hashlib
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend import service
from backend.app import app
from src.models import colab_bundle as cb

URL = "/models/colab-comparison"


def scores(mae):
    return dict(MAE=mae, RMSE=mae+1, R2=.85, WAPE=.2)


def write_bundle(path, winner="XGBoost"):
    path.mkdir()
    validation = {name: scores(10 if name == winner else 20+i) for i, name in enumerate(cb.MODELS)}
    comparison = dict(validation=validation, winner=winner, test=scores(12), features=cb.FEATURES,
                      seed=42, selection="minimum validation MAE, no refit", release=cb.RELEASE,
                      sha256=cb.DATA_SHA, split=cb.BOUNDS, runtime=dict(device="cuda"))
    attribution = dict(method="KernelExplainer" if winner == "MLP" else "TreeExplainer",
                       validation_index=13468, prediction=117, background_prediction=100,
                       units="rentals/hour", effects={
                           k: dict(SHAP=1., median_delta=.5, absolute_difference=.5) for k in cb.FEATURES})
    for name, payload in [(cb.COMPARISON, comparison), (cb.ATTRIBUTIONS, attribution),
                          (cb.RISK, dict(status="EXPERIMENTAL", scope="validation only"))]:
        (path / name).write_text(json.dumps(payload))
    for name in cb.MLP if winner == "MLP" else cb.TREE:
        (path / name).write_bytes(b"opaque bytes, never deserialize")
    sign(path)
    return path


def sign(path):
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in path.iterdir() if p.name != cb.MANIFEST}
    (path / cb.MANIFEST).write_text(json.dumps(manifest))


def archive(path, extra=None):
    target = path.parent / "export.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for p in path.iterdir():
            z.write(p, "colab_gpu/" + p.name)
        if extra:
            z.writestr(extra, "unsafe")
    return target


def test_missing(tmp_path):
    assert cb.load_bundle(tmp_path / "absent")["status"] == "UNAVAILABLE"
    assert cb.load_bundle(tmp_path)["status"] == "UNAVAILABLE"


@pytest.mark.parametrize("winner", cb.MODELS)
def test_exact_leaderboard_and_zip(tmp_path, winner):
    path = write_bundle(tmp_path / "bundle", winner)
    result = cb.load_bundle(path)
    assert result == cb.load_bundle(archive(path))
    assert result["status"] == "VERIFIED" and result["shadow_only"] is True
    assert result["candidates"][0] == dict(name=winner, validation=scores(10), test=scores(12))
    assert all(row["test"] is None for row in result["candidates"][1:])
    assert result["shap_comparison"]["effects"]["yr"]["median_delta"] == .5


@pytest.mark.parametrize("name", [cb.COMPARISON, cb.ATTRIBUTIONS, cb.RISK, "winner_pipeline.joblib"])
def test_tampering(tmp_path, name):
    path = write_bundle(tmp_path / "bundle")
    with (path / name).open("ab") as stream:
        stream.write(b" ")
    for source in (path, archive(path)):
        result = cb.load_bundle(source)
        assert result["status"] == "INVALID" and not result["candidates"]


@pytest.mark.parametrize("name,key", [(cb.COMPARISON, "test"), (cb.COMPARISON, "winner"),
                                      (cb.ATTRIBUTIONS, "effects"), (cb.RISK, "status")])
def test_missing_key_even_with_fresh_checksum(tmp_path, name, key):
    path = write_bundle(tmp_path / "bundle")
    report = json.loads((path / name).read_bytes())
    del report[key]
    (path / name).write_text(json.dumps(report))
    sign(path)
    assert cb.load_bundle(path)["status"] == "INVALID"


@pytest.mark.parametrize("bad", ["../model_a.joblib", "colab_gpu/../model_b.joblib", "/abs",
                                 "C:/unsafe", "colab_gpu\\evil", "colab_gpu/other.json"])
def test_archive_rejects_unsafe_names(tmp_path, bad):
    path = write_bundle(tmp_path / "bundle")
    assert cb.load_bundle(archive(path, bad))["status"] == "INVALID"
    assert not (tmp_path / "model_a.joblib").exists()


@pytest.mark.parametrize("change", ["nan", "winner", "split", "shap", "checkpoint"])
def test_inconsistent_bundle(tmp_path, change):
    path = write_bundle(tmp_path / "bundle")
    file = path / (cb.ATTRIBUTIONS if change == "shap" else cb.COMPARISON)
    data = json.loads(file.read_bytes())
    if change == "nan":
        data["test"]["MAE"] = float("nan")
    elif change == "winner":
        data["winner"] = "LightGBM"
    elif change == "split":
        data["split"]["train"]["rows"] -= 1
    elif change == "shap":
        data["prediction"] += 5
    else:
        (path / "winner_pipeline.joblib").unlink()
    file.write_text(json.dumps(data))
    sign(path)
    assert cb.load_bundle(path)["status"] == "INVALID"


def test_api_auth_and_live_refresh(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ART", tmp_path)
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("DRIFTWATCH_API_KEY", "test-only")
    baseline = "HistGradientBoosting + lags"
    meta = dict(winner=baseline, validation={baseline: scores(22)}, test=scores(21), sha256=cb.DATA_SHA)
    (tmp_path / "model_a_metrics.json").write_text(json.dumps(meta))
    with TestClient(app) as c:
        assert c.get(URL).status_code == 401
        assert c.get(URL, headers={"X-API-Key": "wrong"}).status_code == 403
        c.headers.update({"X-API-Key": "test-only"})
        assert c.get(URL).json()["status"] == "UNAVAILABLE"
        before = c.get("/models").json()
        path = write_bundle(tmp_path / "colab_gpu")
        result = c.get(URL).json()
        assert result["status"] == "VERIFIED" and result["shadow_only"]
        assert result["baseline"]["test"] == scores(21)
        assert result["candidates"][0]["validation"] == scores(10)
        assert result["shap_comparison"]["method"] == "TreeExplainer"
        (path / cb.MANIFEST).write_bytes(b"invalid")
        assert c.get(URL).json()["status"] == "INVALID"
        assert c.get("/models").json() == before and c.get("/monitor/runs").json()["total"] == 0

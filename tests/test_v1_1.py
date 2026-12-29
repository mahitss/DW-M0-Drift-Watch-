"""Authenticated, read-only benchmark and replay client contracts."""

import json
import secrets

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from scripts import demo_replay
from src.data import second_dataset


def test_benchmark_auth_results_and_cache(monkeypatch):
    key = secrets.token_hex()
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("DRIFTWATCH_API_KEY", key)
    calls = []
    evaluate = second_dataset.evaluate

    def capture(cfg):
        calls.append(evaluate(cfg))
        return calls[-1]

    monkeypatch.setattr(second_dataset, "evaluate", capture)
    path = "/benchmarks/second-dataset"
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-API-Key": "bad"}).status_code == 403
        assert not calls
        client.headers["X-API-Key"] = key
        result = client.get(path).json()
        assert result == client.get(path).json() == calls[0]
        assert len(calls) == 1
        assert {k: v["status"] for k, v in result.items()} == {
            "random_half": "NO_DRIFT", "single": "DRIFT", "multi": "DRIFT",
            "missing": "NO_DRIFT", "small": "INSUFFICIENT_EVIDENCE"}
        assert result["missing"]["missing_upper_left"] > 0
        assert client.get("/monitor/runs").json()["total"] == 0
        del client.headers["X-API-Key"]
        assert client.get(path).status_code == 401


@pytest.mark.parametrize("scenario", ["all", "recovery"])
def test_cli_sequence(monkeypatch, capsys, scenario):
    key = secrets.token_hex()
    monkeypatch.setenv("DRIFTWATCH_API_KEY", key)
    requests = []

    def handle(request):
        assert str(request.url) == "http://local.test/monitor/run"
        assert request.method == "POST" and request.headers["X-API-Key"] == key
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "NO_DRIFT", "metrics": {},
                                         "decision": {"level": "NORMAL"}, "risk": {"probability": None}})

    args = ["--scenario", scenario, "--api-url", "http://local.test"]
    assert demo_replay.main(args, transport=httpx.MockTransport(handle)) == 0
    assert [r["window"] for r in requests] == list(range(1, 13))
    assert all(r["labeled_mode"] for r in requests)
    expected = list(demo_replay.STAGES) if scenario == "all" else [scenario]
    assert list(dict.fromkeys(r["scenario"] for r in requests)) == expected
    output = capsys.readouterr()
    assert key not in output.out + output.err and "EXPERIMENTAL" in output.out


def test_cli_rejection_and_invalid_arguments(capsys):
    key = secrets.token_hex()

    def deny(request):
        assert request.headers["X-API-Key"] == key
        return httpx.Response(403, text=key)

    assert demo_replay.main(["--api-key", key], transport=httpx.MockTransport(deny)) == 1
    with pytest.raises(SystemExit) as exc:
        demo_replay.main(["--api-key", key, "--scenario", key])
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert "403" in output.err and key not in output.err + output.out

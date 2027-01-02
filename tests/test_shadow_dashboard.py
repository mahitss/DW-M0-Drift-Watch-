"""Offline dashboard evidence needs neither a running API nor trusted joblib files."""
import json
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest


def test_snapshot_matches_published_replay():
    data = json.loads(Path("dashboard/model_b_shadow.json").read_text())
    assert (data["pairs"], data["failures"]) == (627, 164)
    for key, tp, fp in [("frozen", 58, 53), ("raw", 79, 20), ("candidate", 96, 50)]:
        series = data[key]
        scores = series["scores"]
        assert scores["tp"] == tp == sum(g["tp"] for g in series["families"].values())
        assert scores["fp"] == fp
        assert sum(g["failures"] for g in series["families"].values()) == 164
        if key != "raw":
            bins = series["bins"]
            assert sum(b["count"] for b in bins) == 627
            assert sum(b["count"] * b["observed"] for b in bins) == pytest.approx(164)
            gap = sum(b["count"] * abs(b["observed"] - b["predicted"]) for b in bins)
            assert gap / 627 == pytest.approx(scores["ece5"])


def test_empty_history_still_shows_shadow(monkeypatch):
    def get(self, path, **kwargs):
        payload = {
            "/health": dict(status="ok", auth_enabled=False, webhook_enabled=False,
                            dataset=False, model_a=False),
            "/monitor/runs": dict(items=[], limit=20, total=0),
            "/models": [],
        }[path]
        return httpx.Response(200, json=payload, request=httpx.Request("GET", path))

    monkeypatch.setattr(httpx.Client, "get", get)
    app = AppTest.from_file("../dashboard/app.py", default_timeout=45)
    app.session_state["workspace"] = "Failure Risk (Experimental)"
    app.run()
    assert not app.exception
    assert [m.value for m in app.metric][:2] == ["58.54%", "10.80%"]
    assert len(app.get("plotly_chart")) == 2
    assert app.dataframe[0].value["Recall"].tolist() == ["35.37%", "48.17%", "58.54%"]

"""Incident evidence and dashboard isolation across historical selections."""
from copy import deepcopy

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from src.explainability.incident import analyze_incident


def feature(name, js, flagged=True, **extra):
    return dict(name=name, js=js, drift=flagged, test="ks", reference_n=300,
                current_n=250, severity="HIGH", statistic=.6, q_value=.002,
                reference_mean=1., current_mean=3., psi=.7, **extra)


def report(key=1):
    run = dict(id=key, source="concept", window=3, rows=200, status="DRIFT",
               metrics={"rolling_mae": 45., "anomaly_rate": .08},
               decision=dict(level="CRITICAL", reasons=["performance", "risk", "drift"],
                             confirmed=["drift"]),
               risk=dict(status="AVAILABLE", probability=.75,
                         attributions={"mae": .12, "psi": -.25}))
    return dict(run=run, alert=dict(run_id=key, resolved_at=None),
                features=[feature("wind", .1), feature("temp", .3)])


def test_rankings_do_not_mix_units_or_impute_missing_evidence():
    source = report()
    source["features"].extend([feature("clear", .9, False), feature("unknown", None, None),
                               feature("absent", None), feature("air", .1)])
    before = deepcopy(source)
    result = analyze_incident(source)
    rows = result["contributions"]
    assert [r["name"] for r in rows] == ["temp", "air", "wind"]
    assert [r["share"] for r in rows] == pytest.approx([.6, .2, .2])
    assert result["flagged"] == 4 and result["untested"] == 1
    assert result["effects"] == [("psi", -.25), ("mae", .12)]
    assert source == before


def test_guidance_and_zero_divergence():
    source = report()
    source["features"] = [dict(feature("code", 0), test="chi_square", sparse_expected=True)]
    source["run"]["decision"]["reasons"] += ["quality", "anomalies"]
    result = analyze_incident(source)
    assert result["contributions"][0]["share"] is None
    assert "nulls" in result["actions"][0]
    for hint in ("category", "Sparse", "outlier", "residuals", "next labeled"):
        assert any(hint in a for a in result["actions"])
    source["alert"]["run_id"] = 99
    with pytest.raises(ValueError):
        analyze_incident(source)


@pytest.mark.parametrize("spread,hint", [(0, "constant"), (1, "+2.00"), (5, "tails")])
def test_numeric_checks_depend_on_reference_scale(spread, hint):
    source = report()
    source["features"][1]["reference_std"] = spread
    assert any(hint in a for a in analyze_incident(source)["actions"])


@pytest.mark.parametrize("level,word", [("RECOVERY", "clear"), ("NORMAL", "monitoring"),
                                         ("INSUFFICIENT_EVIDENCE", "counts")])
def test_no_evidence(level, word):
    source = report()
    source["features"] = []
    source["run"].update(status="NO_DRIFT", decision=dict(level=level, reasons=[]))
    source["run"]["risk"]["status"] = "UNLABELED"
    result = analyze_incident(source)
    assert not result["effects"] and not result["contributions"]
    assert word in result["actions"][0]


def test_alerts_selection_uses_export_without_latest_or_writes(monkeypatch):
    newer, older = report(2), report()
    newer["run"].update(source="custom_pair", risk=dict(status="UNAVAILABLE_CUSTOM_PAIR",
                                                       probability=None, attributions={}))
    newer["features"] = [feature("latency", .25)]
    pages = dict(limit=20, total=2, offset=0)
    payloads = {
        "/health": dict(status="ok", auth_enabled=False, webhook_enabled=False,
                        dataset=False, model_a=False),
        "/monitor/runs": dict(pages, items=[newer["run"], older["run"]]),
        "/alerts": dict(pages, items=[
            dict(r["alert"], **r["run"]["decision"], source=r["run"]["source"],
                 created_at="2026-01-01", id=r["run"]["id"]) for r in [newer, older]]),
        "/monitor/runs/1/report": older,
        "/monitor/runs/2/report": newer,
    }
    requests = []

    def send(self, request, **kwargs):
        assert request.method == "GET"
        requests.append(str(request.url))
        return httpx.Response(200, json=payloads[request.url.path], request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    app = AppTest.from_file("../dashboard/app.py", default_timeout=60)
    app.session_state["workspace"] = "Alerts"
    app.run()
    assert not app.exception and app.dataframe[0].value["Feature"].tolist() == ["latency"]
    assert len(app.get("plotly_chart")) == 1
    app.selectbox(key="alerts_run").select(1).run()
    assert not app.exception
    assert app.dataframe[0].value["Feature"].tolist() == ["temp", "wind"]
    assert len(app.get("plotly_chart")) == 2
    assert sum(url.endswith("/1/report?format=json") for url in requests) == 1

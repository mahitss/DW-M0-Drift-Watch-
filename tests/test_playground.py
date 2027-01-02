"""Playground math and end-to-end Streamlit widget interactions."""
import httpx
import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src.drift.playground import demo, simulate

POLICY = {"min_sample_size": 200, "fdr_alpha": .05}


def test_ramp_step_and_identity():
    x = demo().Demand
    original = x.copy()
    for mode in ("Gradual", "Sudden"):
        r = simulate(x, POLICY, mode=mode, intensity=-2, onset=50, anomaly_pct=0, seed=41)
        delta = (r.values-x).to_numpy()
        assert not delta[:300].any()
        expected = np.linspace(0, -2*x.std(), 300) if mode == "Gradual" else -2*x.std()
        np.testing.assert_allclose(delta[300:], expected)
        assert r.diagnostics["status"] == "DRIFT"
    zero = simulate(x, POLICY, mode="Gradual", intensity=0, onset=0, anomaly_pct=0, seed=41)
    assert zero.diagnostics["status"] == "NO_DRIFT"
    pd.testing.assert_series_equal(zero.values, original)
    pd.testing.assert_series_equal(x, original)


def test_spikes_are_repeatable_and_skip_missing_rows():
    x = demo().Demand.iloc[:110].copy()
    x.iloc[:10] = np.nan

    def inject(rate):
        return simulate(x, POLICY, mode="Sudden", intensity=0, onset=0, anomaly_pct=rate, seed=42)

    r = inject(10)
    assert r.diagnostics["status"] == "INSUFFICIENT_EVIDENCE"
    assert len(set(r.spikes)) == 10 and min(r.spikes) >= 10
    assert r.values.isna().equals(x.isna())
    np.testing.assert_allclose(abs(r.values-x).iloc[r.spikes], 6*x.std())
    pd.testing.assert_series_equal(r.values, inject(10).values)
    np.testing.assert_array_equal(r.spikes, inject(20).spikes[:10])
    with pytest.raises(ValueError):
        simulate(pd.Series([1, 1]), POLICY, mode="Gradual", intensity=1, onset=0, anomaly_pct=0, seed=1)


def test_playground_upload_reset_and_no_api_writes(monkeypatch):
    requests = []

    def send(self, request, **kwargs):
        requests.append((request.method, request.url.path))
        payload = {
            "/health": dict(status="ok", auth_enabled=False, webhook_enabled=False,
                            dataset=False, model_a=False),
            "/monitor/runs": dict(items=[], limit=20, total=0),
        }[request.url.path]
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    app = AppTest.from_file("../dashboard/app.py", default_timeout=60)
    app.session_state["workspace"] = "Playground"
    app.run()
    assert not app.exception and len(app.get("plotly_chart")) == 2
    assert app.metric[0].value == "Drift"
    csv = "label,latency\n" + "".join(f"request,{i}\n" for i in range(300))
    app.file_uploader[0].upload("data.csv", csv.encode(), "text/csv").run()
    assert app.selectbox(key="sim_feature").options == ["latency"]
    app.radio(key="sim_mode").set_value("Sudden")
    app.slider(key="sim_intensity").set_value(-3.0).run()
    assert float(app.metric[-1].value) < 0
    next(b for b in app.button if b.label == "Reset to reference").click().run()
    assert app.metric[0].value == "No drift" and float(app.metric[-1].value) == 0
    assert not app.exception
    assert set(requests) == {("GET", "/health"), ("GET", "/monitor/runs")}

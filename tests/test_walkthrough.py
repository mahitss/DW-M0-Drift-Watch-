"""Offline portfolio walkthrough and detector behavior."""
import httpx
from streamlit.testing.v1 import AppTest

from src.monitoring.walkthrough import replay


def test_demo_is_recomputed_with_the_real_policy():
    reference, windows = replay(1.5)
    assert len(reference) == 1200
    assert [w["report"]["alert"]["level"] for w in windows] == [
        "NORMAL", "INFO", "WARNING", "RECOVERY"]
    assert windows[2]["analysis"]["contributions"][0]["name"] == "Demand"
    assert all(w["report"]["run"]["risk"]["probability"] is None for w in windows)
    _, control = replay(0)
    assert all(w["report"]["alert"]["level"] == "NORMAL" for w in control)
    assert windows[0]["frame"].equals(control[0]["frame"])
    assert windows[3]["frame"].equals(control[3]["frame"])


def test_walkthrough_without_api(monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError("The tour must not call the monitoring API")

    monkeypatch.setattr(httpx.Client, "send", reject)
    app = AppTest.from_file("../dashboard/app.py", default_timeout=90)
    app.query_params["demo"] = "1"
    app.run()
    assert not app.exception and app.metric[-1].value == "Normal"
    app.button(key="step_2").click().run()
    assert app.metric[-1].value == "Warning"
    app.slider(key="tour_strength").set_value(0.).run()
    assert app.metric[-1].value == "Normal"
    next(b for b in app.button if b.label == "Restart").click().run()
    assert app.slider(key="tour_strength").value == 1.5
    assert app.session_state["tour_step"] == 0
    assert not app.exception

"""PDF export uses aggregate evidence and the selected source's bounded history."""
from io import BytesIO

from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend import db
from backend.app import app
from backend.pdf_report import render
from backend.schemas import Feature


def feature(name, js):
    return Feature(name=name, status="DRIFT", test="ks", reference_n=500, current_n=230,
                   reference_mean=5., reference_std=2., current_mean=9., current_std=2.,
                   statistic=.35, p_value=.001, q_value=.003, psi=.85, js=js,
                   wasserstein=4., severity="HIGH", drift=True)


def sample():
    decision = dict(level="WARNING", reasons=["drift", "risk"], confirmed=["drift"], risk=.74)
    return dict(source="stream:rentals:forest-v2", window=6, end=None, rows=230, labeled_mode=True,
                status="DRIFT", metrics=dict(max_psi=.85, anomaly_rate=.015, rolling_mae=32.54,
                                             missing_count=0, range_error_count=0, scored_count=230),
                risk=dict(status="AVAILABLE", probability=.74, labeled_mode=True,
                          attributions={"rolling_mae": .12, "max_psi": -.18}), decision=decision)


def test_pdf_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "reports.db").as_posix())
    monkeypatch.setenv("DRIFTWATCH_READ_API_KEY", "read-test")
    monkeypatch.setenv("DRIFTWATCH_INGEST_API_KEY", "write-test")
    with TestClient(app) as client:
        with app.state.db.begin() as conn:
            for i in range(11):
                db.insert_run(conn, dict(sample(), decision=dict(sample()["decision"],
                              reasons=["too-old" if not i else "earlier"])), {}, [])
            db.insert_run(conn, dict(sample(), source="other",
                          decision=dict(sample()["decision"], reasons=["wrong-stream"])), {}, [])
            run = db.insert_run(conn, sample(), {}, [feature("smaller", .1), feature("largest", .3)])
            db.insert_run(conn, dict(sample(), decision=dict(sample()["decision"],
                          reasons=["future-event"])), {}, [])
        db.resolve(app.state.db, run.id)
        path = f"/monitor/runs/{run.id}/report?format=pdf"
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-API-Key": "write-test"}).status_code == 403
        result = client.get(path, headers={"X-API-Key": "read-test"})
        assert result.status_code == 200 and result.headers["content-type"] == "application/pdf"
        assert result.headers["cache-control"] == "no-store"
        assert f"driftwatch-{run.id}.pdf" in result.headers["content-disposition"]
        text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(result.content)).pages)
        for term in ["Recommended checks", "Drift evidence", "BH q", "75.00%", "Alert history",
                     "EXPERIMENTAL", "-18.000", "Verify units", "Resolved 20"]:
            assert term in text
        assert text.index("largest") < text.index("smaller")
        assert text.count("earlier") == 9
        assert all(s not in text for s in ["future-event", "wrong-stream", "too-old", "read-test"])


def test_long_pdf_and_escaped_headers():
    run = dict(sample(), id=7, created_at="2027-01-02T12:00:00+00:00")
    alert = dict(run["decision"], run_id=7, resolved_at=None, created_at=run["created_at"])
    features = [feature(f"sensor-{i:03}-" + "x"*90, .2).model_dump() for i in range(80)]
    features.append(feature('<img src="invalid"/> & 温度', .1).model_dump())
    raw = render(dict(run=run, alert=alert, features=features), [alert])
    pages = PdfReader(BytesIO(raw)).pages
    text = "\n".join(p.extract_text() for p in pages)
    assert len(pages) > 2 and text.count("sensor-079") == 2
    assert '<img src="invalid"/>' in text and r"\u6e29" in text
    assert "Alert history" in text and text.count("BH q") > 1


def test_unavailable_scores_are_not_imputed():
    run = dict(sample(), id=8, created_at="2027-01-02T12:00:00+00:00",
               status="INSUFFICIENT_EVIDENCE", metrics={}, labeled_mode=False,
               risk=dict(status="UNLABELED", probability=None, attributions={}),
               decision=dict(level="INSUFFICIENT_EVIDENCE", reasons=[], confirmed=[]))
    alert = dict(run["decision"], run_id=8, resolved_at=None, created_at=run["created_at"])
    raw = render(dict(run=run, alert=alert, features=[]), [alert])
    text = PdfReader(BytesIO(raw)).pages[0].extract_text()
    assert "Failure probability: N/A" in text and "No feature measurements" in text
    assert "Collect a complete window" in text

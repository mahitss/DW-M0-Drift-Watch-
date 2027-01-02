"""Render the stored decision and current resolution without re-running models."""
from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import db
from .schemas import Run


def markdown(run, features, alert):
    def show(value):
        return "N/A" if value is None else str(value)

    def label(name):
        return "".join(c if c.isalnum() or c in " _-" else f"&#{ord(c)};" for c in name)

    lines = [
        f"# DriftWatch incident report · Run {run.id}", "",
        f"Recorded {run.created_at} · Source `{run.source}` · Window {run.window} · "
        f"{run.rows} rows · Labeled {run.labeled_mode}", "",
        f"**Alert** {run.decision.level} · Reasons {', '.join(run.decision.reasons) or 'none'} · "
        f"Resolved {show(alert['resolved_at'])}", "",
        f"## Drift · {run.status}", "",
        "| Feature | Status | Test | KS / χ² | PSI | JS | Wasserstein | q-value |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for f in features:
        lines.append("| " + " | ".join(map(show, (label(f.name), f.status, f.test, f.statistic,
                                                  f.psi, f.js, f.wasserstein, f.q_value))) + " |")
    lines.extend(["", "## Quality and anomalies", "",
                  "N/A indicates an unavailable measurement or a count absent from historical records.", ""])
    for key in ("missing_count", "missing_rate", "range_error_count", "duplicates",
                "scored_count", "anomaly_count", "anomaly_rate", "rolling_mae"):
        lines.append(f"- {key.replace('_', ' ').capitalize()} = {show(run.metrics.get(key))}")
    lines.extend(["", f"## Model B · EXPERIMENTAL · {run.risk.status}", "",
                  run.risk.disclaimer, "", f"Risk probability = {show(run.risk.probability)}", "",
                  "### Signed attributions", ""])
    lines.extend(f"- {key} = {value}" for key, value in run.risk.attributions.items())
    if not run.risk.attributions:
        lines.append("N/A")
    return "\n".join(lines) + "\n"


def export(engine, key, fmt):
    features = db.drift(engine, key) if 0 < key < 2**63 else None
    if features is None:
        raise HTTPException(404, "Run not found")
    with engine.connect() as conn:
        run = Run(id=key, **conn.scalar(select(db.runs.c.payload).where(db.runs.c.id == key)))
        if fmt == "pdf":
            history = conn.execute(
                select(db.alerts).join(db.runs, db.runs.c.id == db.alerts.c.run_id)
                .where(db.runs.c.source == run.source, db.runs.c.id <= key)
                .order_by(db.runs.c.id.desc()).limit(10)).all()
            event = history[0]
        else:
            event = conn.execute(select(db.alerts).where(db.alerts.c.run_id == key)).one()
    alert = dict(id=event.id, run_id=key, resolved_at=event.resolved_at, **event.payload)
    headers = {"Content-Disposition": f'attachment; filename="driftwatch-{key}.{fmt}"',
               "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if fmt in {"json", "pdf"}:
        report = dict(run=run.model_dump(), alert=alert, features=[f.model_dump() for f in features])
        if fmt == "pdf":
            from .pdf_report import render

            events = [dict(run_id=h.run_id, resolved_at=h.resolved_at, **h.payload) for h in history]
            return Response(render(report, events), media_type="application/pdf", headers=headers)
        return JSONResponse(report, headers=headers)
    return Response(markdown(run, features, alert), media_type="text/markdown", headers=headers)

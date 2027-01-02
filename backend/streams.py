"""Named external regression streams. Persist aggregates and fingerprints only."""
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import func, select, true

from src.alerts.engine import AlertEngine
from . import db, upload
from .schemas import Page, Risk, Run, StreamSnapshot

IDENTIFIER = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$"


def source(dataset, model):
    return f"stream:{dataset}:{model}"


def prepare(files, monitor):
    reference, current = (upload.parse_csv(raw, general=True, numeric_only=True) for raw in files)
    for frame in (reference, current):
        if any(name.lower() in {"prediction", "actual"} and name != name.lower() for name in frame):
            raise HTTPException(422, "Use lowercase prediction and actual headers.")
        if "prediction" not in frame or frame.prediction.isna().any():
            raise HTTPException(422, "Both CSVs require a complete numeric prediction column.")
    if "actual" in reference:
        reference.pop("actual")
    actual = current.pop("actual") if "actual" in current else None
    if set(current) != set(reference):
        raise HTTPException(422, "Numeric inputs and prediction must match the reference schema.")
    minimum = monitor.cfg["drift_policy"]["min_sample_size"]
    if reference.count().min() < minimum:
        raise HTTPException(422, f"Reference needs at least {minimum} observations per column.")
    current = current[reference.columns]
    payload, _, details = upload.analyze(reference, current, monitor, pair=True)
    labeled = actual is not None and bool(actual.notna().any())
    # Match rows, inputs and label availability across models without including predictions.
    cohort = current.drop(columns="prediction").sort_index(axis=1)
    cohort["actual"] = actual if actual is not None else float("nan")
    fingerprint = sha256(cohort.to_csv(index=False).encode()).hexdigest()
    errors = (current.prediction - actual).dropna() if labeled else None
    prediction = next(f for f in details if f.name == "prediction")
    payload["metrics"].update(
        prediction_psi=prediction.psi, prediction_mean=float(current.prediction.mean()),
        prediction_drift=int(prediction.drift) if prediction.drift is not None else None,
        label_count=len(errors) if labeled else 0,
        rolling_mae=float(errors.abs().mean()) if labeled else None,
        rmse=float((errors**2).mean()**.5) if labeled else None)
    payload.update(source_type="model_stream", labeled_mode=labeled, model_b_status=None,
                   risk=Risk(status="UNAVAILABLE", labeled_mode=labeled).model_dump())
    return payload, details, fingerprint


def record(engine, monitor, dataset, model, files, enqueue):
    payload, details, cohort = prepare(files, monitor)
    key = source(dataset, model)
    digest = sha256(files[0]).hexdigest()
    with engine.begin() as conn:
        # Serialize first registration and read-modify-write across API workers.
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        elif conn.dialect.name == "postgresql":
            conn.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
        prior = db.previous(conn, key)
        if prior and prior["reference_sha256"] != digest:
            raise HTTPException(409, "Reference differs. Reuse the original CSV or version the stream ID.")
        policy = AlertEngine(monitor.cfg)
        policy.active = prior.get("active", False)
        policy.streaks = prior.get("streaks", {})
        m = payload["metrics"]
        decision = policy.update(payload["status"], missing_rate=m["missing_rate"],
                                 anomaly_rate=m["anomaly_rate"] if m["anomaly_rate"] is not None
                                 else float("nan"))
        window = prior.get("window", 0) + 1
        payload.update(source=key, window=window, decision=decision)
        state = dict(window=window, active=policy.active, streaks=policy.streaks,
                     reference_sha256=digest, evaluation_sha256=cohort)
        return db.insert_run(conn, payload, state, details, enqueue=enqueue)


def snapshots(engine, limit, offset):
    runs = db.runs
    latest = (select(func.max(runs.c.id).label("id")).where(runs.c.source.like("stream:%"))
              .group_by(runs.c.source).subquery())
    count = select(func.count().label("total")).select_from(latest).subquery()
    page = (select(runs).join(latest, latest.c.id == runs.c.id).order_by(runs.c.source)
            .limit(limit).offset(offset).subquery())
    with engine.connect() as conn:
        rows = conn.execute(select(count.c.total, page).select_from(count.outerjoin(page, true()))
                            .order_by(page.c.source)).all()
    items = []
    for row in rows:
        if row.id is not None:
            _, dataset, model = row.source.split(":")
            items.append(StreamSnapshot(dataset=dataset, model=model,
                                        reference_sha256=row.state["reference_sha256"],
                                        evaluation_sha256=row.state["evaluation_sha256"],
                                        latest=Run(id=row.id, **row.payload)))
    return Page[StreamSnapshot](items=items, total=rows[0].total, limit=limit, offset=offset)

"""SQLAlchemy Core storage. One atomic transaction per monitoring decision."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import (JSON, Column, ForeignKey, Integer, MetaData, String, Table,
                        create_engine, func, select, true)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import StaticPool

from .schemas import Alert, Delivery, Feature, LivePoint, Model, Page, Run

schema = MetaData()
runs = Table("monitoring_runs", schema,
             Column("id", Integer, primary_key=True), Column("source", String, index=True),
             Column("payload", JSON, nullable=False), Column("state", JSON, nullable=False))
features = Table("feature_drift_results", schema,
                 Column("run_id", ForeignKey(runs.c.id), primary_key=True),
                 Column("name", String, primary_key=True), Column("payload", JSON, nullable=False))
alerts = Table("alerts", schema, Column("id", Integer, primary_key=True),
               Column("run_id", ForeignKey(runs.c.id), unique=True, nullable=False),
               Column("payload", JSON, nullable=False), Column("resolved_at", String))
registry = Table("model_registry", schema, Column("name", String, primary_key=True),
                 Column("payload", JSON, nullable=False))
deliveries = Table(
    "webhook_deliveries", schema,
    Column("run_id", ForeignKey(runs.c.id), primary_key=True),
    Column("alert_state", String, nullable=False),
    Column("status", String, nullable=False),
    Column("attempts", Integer, nullable=False, default=0),
    Column("max_attempts", Integer, nullable=False, default=3),
    Column("last_status_code", Integer),
    Column("last_error", String(48)),
    Column("next_retry_at", String, index=True),
    Column("updated_at", String, nullable=False))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def initialize(models: list[Model]) -> Engine:
    url = os.getenv("DATABASE_URL", "sqlite:///artifacts/driftwatch.db")
    options = {"pool_pre_ping": True, "hide_parameters": True}
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite"):
        Path("artifacts").mkdir(exist_ok=True)
        options["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url == "sqlite://":
            options["poolclass"] = StaticPool
    engine = create_engine(url, **options)
    schema.create_all(engine)
    with engine.begin() as conn:
        for model in models:
            conn.execute(registry.delete().where(registry.c.name == model.name))
            conn.execute(registry.insert().values(name=model.name, payload=model.model_dump()))
    return engine


def previous(conn: Connection, source: str) -> dict:
    return conn.scalar(select(runs.c.state).where(runs.c.source == source)
                       .order_by(runs.c.id.desc()).limit(1)) or {}


def insert_run(conn: Connection, payload: dict, state: dict, details: list[Feature],
               *, enqueue: bool = False) -> Run:
    source = payload["source"]
    created = now()
    payload["created_at"] = created
    result = conn.execute(runs.insert().values(source=source, payload=payload, state=state))
    key = result.inserted_primary_key[0]
    run = Run(id=key, **payload)
    if details:
        conn.execute(features.insert(), [
            dict(run_id=key, name=f.name, payload=f.model_dump()) for f in details])
    decision = dict(source=source, created_at=created, **run.decision.model_dump())
    conn.execute(alerts.insert().values(run_id=key, payload=decision))
    if enqueue and run.decision.level in {"WARNING", "CRITICAL"}:
        conn.execute(deliveries.insert().values(
            run_id=key, alert_state=run.decision.level, status="PENDING",
            next_retry_at=created, updated_at=created))
    return run


def delivery_history(engine: Engine, limit: int, offset: int) -> Page[Delivery]:
    with engine.connect() as conn:
        count = select(func.count().label("total")).select_from(deliveries).subquery()
        page = select(deliveries).order_by(deliveries.c.run_id.desc()).limit(limit).offset(offset).subquery()
        rows = conn.execute(select(count.c.total, page).select_from(count.outerjoin(page, true()))
                            .order_by(page.c.run_id.desc())).mappings().all()
        items = [Delivery(**{k: row[k] for k in page.c.keys()}) for row in rows if row.run_id is not None]
        return Page[Delivery](items=items, total=rows[0].total, limit=limit, offset=offset)


def due(engine: Engine) -> list[int]:
    c = deliveries.c
    stamp = now()
    eligible = (c.status == "PENDING", c.next_retry_at <= stamp)
    with engine.begin() as conn:
        # A process may have stopped after claiming its final attempt.
        conn.execute(deliveries.update().where(*eligible, c.attempts >= c.max_attempts)
                     .values(status="EXHAUSTED", last_error="lease_expired",
                             next_retry_at=None, updated_at=stamp))
        return list(conn.scalars(select(c.run_id).where(*eligible)
                                 .order_by(c.next_retry_at, c.run_id).limit(16)))


def claim(engine: Engine, key: int) -> tuple[Run, int] | None:
    """Reserve one attempt across workers without holding a transaction over HTTP."""
    c = deliveries.c
    stamp = datetime.now(timezone.utc)
    with engine.begin() as conn:
        result = conn.execute(deliveries.update().where(
            c.run_id == key, c.status == "PENDING", c.next_retry_at <= stamp.isoformat(),
            c.attempts < c.max_attempts).values(
                attempts=c.attempts + 1, updated_at=stamp.isoformat(),
                next_retry_at=(stamp + timedelta(seconds=60)).isoformat()))
        if result.rowcount != 1:
            return None
        row = conn.execute(select(runs.c.payload, c.attempts).select_from(
            deliveries.join(runs)).where(c.run_id == key)).one()
        return Run(id=key, **row.payload), row.attempts


def finish(engine: Engine, key: int, attempt: int, code: int | None, error: str | None) -> str | None:
    c = deliveries.c
    stamp = datetime.now(timezone.utc)
    with engine.begin() as conn:
        maximum = conn.scalar(select(c.max_attempts).where(c.run_id == key))
        status = "DELIVERED" if error is None else "EXHAUSTED" if attempt >= maximum else "PENDING"
        retry = None
        if status == "PENDING":
            retry = (stamp + timedelta(seconds=30 * 2 ** (attempt - 1))).isoformat()
        # A stale worker must never overwrite a later claim.
        result = conn.execute(deliveries.update().where(
            c.run_id == key, c.attempts == attempt, c.status == "PENDING").values(
                last_status_code=code, last_error=error, status=status,
                next_retry_at=retry, updated_at=stamp.isoformat()))
        return status if result.rowcount == 1 else None


def metric_values(engine: Engine):
    latest = select(runs.c.payload).order_by(runs.c.id.desc()).limit(1)
    with engine.connect() as conn:
        return conn.execute(select(
            select(func.count()).select_from(runs).scalar_subquery().label("runs"),
            select(func.count()).select_from(alerts).where(
                alerts.c.resolved_at.is_(None)).scalar_subquery().label("active"),
            latest.scalar_subquery().label("latest"),
            select(func.coalesce(func.sum(deliveries.c.attempts), 0)).scalar_subquery()
            .label("attempts"))).one()


def history(engine: Engine, limit: int, offset: int, source: str | None = None) -> Page[Run]:
    with engine.connect() as conn:
        # Count and rows must observe the same snapshot, including an empty page.
        scope = runs.c.source == source if source is not None else true()
        count = select(func.count().label("total")).select_from(runs).where(scope).subquery()
        page = (select(runs.c.id, runs.c.payload).where(scope).order_by(runs.c.id.desc())
                .limit(limit).offset(offset).subquery())
        query = (select(count.c.total, page.c.id, page.c.payload)
                 .select_from(count.outerjoin(page, true())).order_by(page.c.id.desc()))
        rows = conn.execute(query).all()
        total = rows[0].total
        items = [Run(id=r.id, **r.payload) for r in rows if r.id is not None]
        return Page[Run](items=items, total=total, limit=limit, offset=offset)


def live_points(engine: Engine, sources: list[str], depth: int) -> list[LivePoint]:
    """One snapshot, with an independent history budget for each source."""
    selected = sources or (
        select(runs.c.source).group_by(runs.c.source)
        .order_by(func.max(runs.c.id).desc()).limit(5)
    )
    # Rank IDs before fetching JSON so historical payloads stay out of the sort.
    position = func.row_number().over(partition_by=runs.c.source, order_by=runs.c.id.desc())
    ranked = (select(runs.c.id, position.label("position"))
              .where(runs.c.source.in_(selected)).subquery())
    query = (select(runs.c.id, runs.c.payload, alerts.c.resolved_at)
             .select_from(ranked.join(runs, runs.c.id == ranked.c.id)
                          .join(alerts, alerts.c.run_id == runs.c.id))
             .where(ranked.c.position <= depth).order_by(runs.c.id.desc()))
    points = []
    with engine.connect() as conn:
        for run_id, payload, resolved in conn.execute(query):
            metrics, decision = payload["metrics"], payload["decision"]
            points.append(LivePoint(
                run_id=run_id, source=payload["source"], window=payload["window"],
                created_at=payload["created_at"], status=payload["status"],
                max_psi=metrics.get("max_psi"), prediction_psi=metrics.get("prediction_psi"),
                drifting_feature_share=metrics.get("drifting_feature_share"),
                anomaly_rate=metrics.get("anomaly_rate"), level=decision["level"],
                reasons=decision["reasons"], resolved_at=resolved))
    return points


def drift(engine: Engine, key: int) -> list[Feature] | None:
    with engine.connect() as conn:
        if conn.scalar(select(runs.c.id).where(runs.c.id == key)) is None:
            return None
        return [Feature(**p) for p in conn.scalars(
            select(features.c.payload).where(features.c.run_id == key))]


def alert_history(engine: Engine, limit: int, offset: int) -> Page[Alert]:
    with engine.connect() as conn:
        total = conn.scalar(select(func.count()).select_from(alerts))
        query = select(alerts).order_by(alerts.c.id.desc()).limit(limit).offset(offset)
        items = [Alert(id=r.id, run_id=r.run_id, resolved_at=r.resolved_at, **r.payload)
                 for r in conn.execute(query)]
        return Page[Alert](items=items, total=total, limit=limit, offset=offset)


def resolve(engine: Engine, key: int) -> Alert | None:
    with engine.begin() as conn:
        conn.execute(alerts.update().where(alerts.c.id == key, alerts.c.resolved_at.is_(None))
                     .values(resolved_at=now()))
        r = conn.execute(select(alerts).where(alerts.c.id == key)).first()
        return Alert(id=key, run_id=r.run_id, resolved_at=r.resolved_at, **r.payload) if r else None

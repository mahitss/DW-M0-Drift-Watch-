"""SQLAlchemy Core storage. One atomic transaction per monitoring decision."""

import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (JSON, Column, ForeignKey, Integer, MetaData, String, Table,
                        create_engine, func, select, true)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import StaticPool

from .schemas import Alert, Feature, Model, Page, Run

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


def insert_run(conn: Connection, payload: dict, state: dict, details: list[Feature]) -> Run:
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
    return run


def history(engine: Engine, limit: int, offset: int) -> Page[Run]:
    with engine.connect() as conn:
        # Count and rows must observe the same snapshot, including an empty page.
        count = select(func.count().label("total")).select_from(runs).subquery()
        page = (select(runs.c.id, runs.c.payload).order_by(runs.c.id.desc())
                .limit(limit).offset(offset).subquery())
        query = (select(count.c.total, page.c.id, page.c.payload)
                 .select_from(count.outerjoin(page, true())).order_by(page.c.id.desc()))
        rows = conn.execute(query).all()
        total = rows[0].total
        items = [Run(id=r.id, **r.payload) for r in rows if r.id is not None]
        return Page[Run](items=items, total=total, limit=limit, offset=offset)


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

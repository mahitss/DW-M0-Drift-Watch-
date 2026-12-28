"""Local monitoring HTTP service. Start with python -m uvicorn backend.app:app."""

from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import db, service
from .schemas import Alert, Feature, Health, Latest, Model, Request, Run


@asynccontextmanager
async def lifespan(app: FastAPI):
    models = service.models()
    app.state.db = db.initialize(models)
    app.state.monitor = service.Monitor(models)
    try:
        yield
    finally:
        app.state.db.dispose()


app = FastAPI(title="DriftWatch", lifespan=lifespan)
writer = Lock()


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]})


@app.exception_handler(Exception)
async def internal_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Monitoring service error"})


@app.get("/health")
def health() -> Health:
    return service.health()


@app.get("/models")
def models() -> list[Model]:
    with app.state.db.connect() as conn:
        return [Model(**p) for p in conn.scalars(
            select(db.registry.c.payload).order_by(db.registry.c.name))]


@app.post("/monitor/run")
def monitor(req: Request) -> Run:
    source = req.scenario or f"batch:{req.stream}"
    with writer, app.state.db.begin() as conn:
        state = {} if req.scenario else db.previous(conn, source)
        return db.insert_run(conn, *app.state.monitor.evaluate(req, source, state))


@app.get("/monitor/runs")
def runs() -> list[Run]:
    return db.history(app.state.db)


@app.get("/drift/features/{run_id}")
def drift(run_id: int) -> list[Feature]:
    rows = db.drift(app.state.db, run_id)
    if rows is None:
        raise HTTPException(404, "Run not found")
    return rows


@app.get("/risk/latest")
def latest() -> Latest:
    with app.state.db.connect() as conn:
        row = conn.execute(select(db.runs.c.id, db.runs.c.payload)
                           .order_by(db.runs.c.id.desc()).limit(1)).first()
        if row is None:
            raise HTTPException(404, "No runs yet")
        return Latest(run_id=row.id, **row.payload["risk"])


@app.get("/alerts")
def alerts() -> list[Alert]:
    return db.alert_history(app.state.db)


@app.post("/alerts/{alert_id}/resolve")
def resolve(alert_id: int) -> Alert:
    result = db.resolve(app.state.db, alert_id)
    if result is None:
        raise HTTPException(404, "Alert not found")
    return result

"""Local monitoring HTTP service. Start with python -m uvicorn backend.app:app."""

import json
import logging
from typing import Literal

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request as HTTPRequest
from starlette.routing import get_route_path
from contextlib import asynccontextmanager
from threading import Lock
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.data import second_dataset
from src.models import colab_bundle

from . import db, service, streams, upload, reports, webhooks
from .auth import Access
from .schemas import (Alert, BenchmarkModel, ColabComparison, Delivery, DigitsBenchmark, Feature, Health, Latest, Model, Page,
                      LivePoint, Readiness, Request, Run, StreamSnapshot)


logger = logging.getLogger("driftwatch.http")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.access = Access()
    app.state.requests = 0
    if not app.state.access.enabled:
        logger.warning(json.dumps(dict(timestamp=db.now(), level="WARNING",
                                      message="API key authentication disabled. Local development only.")))
    models = service.models()
    app.state.db = db.initialize(models)
    app.state.hooks = webhooks.Dispatcher(app.state.db)
    app.state.monitor = service.Monitor(models)
    app.state.digits = None
    app.state.benchmark_lock = Lock()
    try:
        app.state.hooks.start()
        yield
    finally:
        await app.state.hooks.close()
        app.state.db.dispose()


app = FastAPI(title="DriftWatch", version="1.8.0-rc1", lifespan=lifespan)
writer = Lock()


@app.middleware("http")
async def observe(request, call_next):
    """Generate our own IDs and log only route templates, never user input."""
    started = perf_counter()
    app.state.requests += 1  # Middleware runs on the worker event loop.
    request_id = uuid4().hex
    try:
        if get_route_path(request.scope) not in {"/health", "/ready", "/docs", "/openapi.json",
                                                "/redoc", "/docs/oauth2-redirect"}:
            request.app.state.access.check(request)
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
    except Exception:
        response = JSONResponse({"detail": "Monitoring service error"}, status_code=500)
    response.headers["X-Request-ID"] = request_id
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path is None:
        # Rejections can happen before routing. Match against registered templates only.
        path = next((r.path for r in app.routes if r.path_regex.fullmatch(request.url.path)), "<unknown>")
    logger.info(json.dumps(dict(timestamp=db.now(), method=request.method, path=path,
                                status_code=response.status_code, request_id=request_id,
                                latency_ms=round((perf_counter() - started) * 1000, 3))))
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]})


@app.get("/health")
def health() -> Health:
    result = service.health(app.state.access.enabled)
    result.webhook_enabled = app.state.hooks.url is not None
    return result


@app.get("/ready")
def ready(response: Response) -> Readiness:
    try:
        with app.state.db.connect() as conn:
            database = conn.scalar(select(1)) == 1
    except SQLAlchemyError:
        database = False
    artifacts = health().status == "ok"
    if not (database and artifacts):
        response.status_code = 503
    return Readiness(status="ready" if database and artifacts else "not_ready",
                     database=database, artifacts=artifacts)


@app.get("/metrics", response_class=Response)
def metrics() -> Response:
    values = db.metric_values(app.state.db)
    psi = (values.latest or {}).get("metrics", {}).get("max_psi")
    samples = (
        ("requests_total", "counter", app.state.requests),
        ("monitor_runs_total", "counter", values.runs),
        ("active_alerts", "gauge", values.active),
        ("latest_max_psi", "gauge", "NaN" if psi is None else psi),
        ("webhook_deliveries_total", "counter", values.attempts),
    )
    body = "".join(f"# TYPE driftwatch_{name} {kind}\ndriftwatch_{name} {value}\n"
                   for name, kind, value in samples)
    return Response(body, media_type="text/plain; version=0.0.4", headers={"Cache-Control": "no-store"})


@app.get("/webhooks/deliveries")
def deliveries(limit: int = Query(50, ge=1, le=200),
               offset: int = Query(0, ge=0, le=2**63-1)) -> Page[Delivery]:
    return db.delivery_history(app.state.db, limit, offset)


@app.post("/webhooks/retry")
async def retry() -> dict[str, int]:
    return {"attempted": await app.state.hooks.retry()}


@app.get("/models")
def models() -> list[Model]:
    with app.state.db.connect() as conn:
        return [Model(**p) for p in conn.scalars(
            select(db.registry.c.payload).order_by(db.registry.c.name))]


@app.get("/models/colab-comparison")
def colab_comparison(response: Response) -> ColabComparison:
    """Report offline results only. No external model enters the serving path."""
    response.headers["Cache-Control"] = "no-store"
    meta = next(m.metadata for m in models() if m.name == "model_a")
    baseline = None
    if (meta.get("winner") == "HistGradientBoosting + lags"
            and meta.get("sha256") == colab_bundle.DATA_SHA):
        baseline = BenchmarkModel(name="HistGradientBoostingRegressor",
                                  validation=meta["validation"][meta["winner"]], test=meta["test"])
    path = service.ART / "colab_gpu"
    archive = service.ART / "driftwatch_colab_gpu.zip"
    if not path.exists() and not path.is_symlink() and archive.exists():
        path = archive
    return ColabComparison(baseline=baseline, **colab_bundle.load_bundle(path))


@app.get("/benchmarks/second-dataset")
def digits_benchmark() -> DigitsBenchmark:
    """Compute once per application lifetime without touching monitoring history."""
    with app.state.benchmark_lock:
        if app.state.digits is None:
            result = second_dataset.evaluate(app.state.monitor.cfg)
            app.state.digits = DigitsBenchmark.model_validate(result)
        return app.state.digits


@app.post("/monitor/run")
async def monitor(req: Request) -> Run:
    run = await run_in_threadpool(record_run, req)
    app.state.hooks.notify(run)
    return run


def record_run(req: Request) -> Run:
    source = req.scenario or f"batch:{req.stream}"
    with writer, app.state.db.begin() as conn:
        state = {} if req.scenario else db.previous(conn, source)
        return db.insert_run(conn, *app.state.monitor.evaluate(req, source, state),
                             enqueue=app.state.hooks.url is not None)


def record_upload(files: tuple[bytes, ...]) -> Run:
    with writer:
        evaluate = upload.compare if len(files) == 2 else upload.evaluate
        result = evaluate(*files, app.state.monitor)
        with app.state.db.begin() as conn:
            return db.insert_run(conn, *result, enqueue=app.state.hooks.url is not None)


@app.post("/monitor/upload", openapi_extra={
    "requestBody": {"required": True, "content": {"multipart/form-data": {
        "schema": {"type": "object", "required": ["file"],
                   "properties": {"file": {"type": "string", "format": "binary"}}},
        "encoding": {"file": {"contentType": "text/csv"}},
    }}}
})
async def upload_csv(request: HTTPRequest) -> Run:
    """Monitor an unlabeled UTF-8 weather CSV (5 MiB maximum) against UCI Train."""
    return await process_csv(request, ("file",))


PAIR = ("reference_file", "current_file")


PAIR_SCHEMA = {
    "requestBody": {"required": True, "content": {"multipart/form-data": {
        "schema": {"type": "object", "required": list(PAIR),
                   "properties": {k: {"type": "string", "format": "binary"} for k in PAIR}},
        "encoding": {k: {"contentType": "text/csv"} for k in PAIR},
    }}}
}


@app.post("/monitor/compare", openapi_extra=PAIR_SCHEMA)
async def compare_csv(request: HTTPRequest) -> Run:
    """Compare shared numeric features in two independent CSVs (5 MiB each)."""
    return await process_csv(request, PAIR)


@app.post("/monitor/streams", openapi_extra=PAIR_SCHEMA)
async def monitor_stream(request: HTTPRequest, dataset: str = Query(pattern=streams.IDENTIFIER),
                         model: str = Query(pattern=streams.IDENTIFIER)) -> Run:
    """Record one external prediction batch under an immutable reference."""
    files = await upload.receive(request, PAIR)
    run = await run_in_threadpool(streams.record, app.state.db, app.state.monitor, dataset,
                                  model, files, app.state.hooks.url is not None)
    app.state.hooks.notify(run)
    return run


@app.get("/monitor/live")
def live(response: Response, source: list[str] | None = Query(None, max_length=5),
         depth: int = Query(20, ge=1, le=50)) -> list[LivePoint]:
    """Newest first across pinned sources or the five most recently active sources."""
    if source and any(not s or len(s) > 104 for s in source):
        raise HTTPException(422, "Invalid monitoring source.")
    response.headers["Cache-Control"] = "no-store"
    return db.live_points(app.state.db, source or [], depth)


@app.get("/monitor/streams")
def stream_list(limit: int = Query(50, ge=1, le=200),
                offset: int = Query(0, ge=0, le=2**63-1)) -> Page[StreamSnapshot]:
    return streams.snapshots(app.state.db, limit, offset)


async def process_csv(request, fields):
    run = await run_in_threadpool(record_upload, await upload.receive(request, fields))
    app.state.hooks.notify(run)
    return run


@app.get("/monitor/runs/{run_id}/report")
def report(run_id: int, format: Literal["md", "json", "pdf"] = "md") -> Response:
    return reports.export(app.state.db, run_id, format)


@app.get("/monitor/runs")
def runs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=2**63-1),
         dataset: str | None = Query(None, pattern=streams.IDENTIFIER),
         model: str | None = Query(None, pattern=streams.IDENTIFIER)) -> Page[Run]:
    if (dataset is None) != (model is None):
        raise HTTPException(422, "Provide dataset and model together.")
    key = streams.source(dataset, model) if dataset else None
    return db.history(app.state.db, limit, offset, key)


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
def alerts(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=2**63-1)) -> Page[Alert]:
    return db.alert_history(app.state.db, limit, offset)


@app.post("/alerts/{alert_id}/resolve")
def resolve(alert_id: int) -> Alert:
    result = db.resolve(app.state.db, alert_id)
    if result is None:
        raise HTTPException(404, "Alert not found")
    return result

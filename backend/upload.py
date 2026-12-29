"""Bounded, single-part CSV ingestion. No filesystem or model artifact access."""
import csv
import io
import math
from array import array

import pandas as pd
from fastapi import HTTPException, Request
from python_multipart.multipart import MultipartParser, parse_options_header

from src.alerts.engine import AlertEngine
from src.anomaly.detector import fit_anomaly_detector, score_anomalies, validate_data_quality
from src.drift.detectors import evaluate_feature_drift
from src.monitoring.features import WEATHER
from .schemas import Feature, Risk

LIMIT = 5 * 1024 * 1024
ENVELOPE = LIMIT + 8192
TOO_LARGE = "CSV exceeds the 5 MiB limit."


async def receive(request: Request) -> bytes:
    """Bound even chunked requests before parsing. Only accept one file field."""
    media, params = parse_options_header(request.headers.get("content-type", ""))
    boundary = params.get(b"boundary", b"")
    if media != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        raise HTTPException(422, "Expected a multipart CSV file.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > ENVELOPE:
            raise HTTPException(413, TOO_LARGE)
        body.extend(chunk)

    if not body.startswith(b"--" + boundary + b"\r\n") or body.find(b"\r\n\r\n", 0, 8192) < 0:
        raise HTTPException(422, "Invalid multipart headers.")
    headers = {}
    data = bytearray()
    complete = False
    field = bytearray()
    value = bytearray()

    def begin():
        if headers:
            raise ValueError

    def header_end():
        name = bytes(field).lower()
        if name in headers:
            raise ValueError
        headers[name] = bytes(value)
        field.clear()
        value.clear()

    def headers_finished():
        kind, opts = parse_options_header(headers.get(b"content-disposition", b""))
        mime, _ = parse_options_header(headers.get(b"content-type", b""))
        if (kind != b"form-data" or opts.get(b"name") != b"file"
                or not opts.get(b"filename", b"").lower().endswith(b".csv")
                or mime not in (b"text/csv", b"application/csv")):
            raise HTTPException(422, "Supply one .csv file with CSV content type.")

    def finish():
        nonlocal complete
        complete = True

    try:
        parser = MultipartParser(boundary, {
            "on_part_begin": begin,
            "on_header_field": lambda b, i, j: field.extend(b[i:j]),
            "on_header_value": lambda b, i, j: value.extend(b[i:j]),
            "on_header_end": header_end,
            "on_headers_finished": headers_finished,
            "on_part_data": lambda b, i, j: data.extend(b[i:j]),
            "on_end": finish,
        })
        parser.write(bytes(body))
        parser.finalize()
        if not complete or not headers:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Malformed multipart upload.") from None
    if len(data) > LIMIT:
        raise HTTPException(413, TOO_LARGE)
    return bytes(data)


def parse_csv(raw: bytes) -> pd.DataFrame:
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        names = next(rows, [])
        if not names or len(set(names)) != len(names) or not set(names) <= set(WEATHER):
            raise HTTPException(422, "Use distinct columns from temp, atemp, hum, windspeed only.")
        columns = {name: array("d") for name in names}
        for row in rows:
            if len(row) != len(names):
                raise ValueError
            for name, cell in zip(names, row):
                if cell.strip():
                    if not cell.isascii() or "_" in cell:
                        raise ValueError
                    number = float(cell)
                    if not math.isfinite(number) or abs(number) > 1e30:
                        raise ValueError
                else:
                    number = math.nan
                columns[name].append(number)
        frame = pd.DataFrame(columns)
        if frame.empty or frame.isna().all().all():
            raise ValueError
        return frame
    except (csv.Error, ValueError, OverflowError):
        raise HTTPException(422, "Expected UTF-8 CSV with finite numeric observations and consistent rows.") from None


def evaluate(raw: bytes, monitor):
    batch = parse_csv(raw)
    names = list(batch)
    train = monitor.training[names]
    report = evaluate_feature_drift(train, batch, names, [], monitor.cfg)
    details = [Feature(name=name, **values) for name, values in report["features"].items()]
    quality = validate_data_quality(batch)
    valid = batch.dropna()
    scores = score_anomalies(fit_anomaly_detector(train), valid) if len(valid) else None
    rate = scores["anomaly_rate"] if scores else None
    tested = report["summary"]["tested"]
    flags = report["summary"]["flagged"]
    missing = int(batch.isna().sum().sum())
    errors = sum(quality["out_of_range"].values())
    metrics = dict(max_psi=max((f.psi for f in details if f.psi is not None), default=None),
                   drifting_feature_count=flags, drifting_feature_share=flags/tested if tested else None,
                   missing_count=missing, missing_rate=missing/batch.size, range_error_count=errors,
                   duplicates=quality["duplicates"], scored_count=len(valid), anomaly_rate=rate,
                   anomaly_count=int(scores["flags"].sum()) if scores else None)
    status = report["status"]
    decision = AlertEngine(monitor.cfg).update(status, anomaly_rate=rate if rate is not None else math.nan,
                                               missing_rate=missing/batch.size, range_error_count=errors)
    risk = Risk(status="UNAVAILABLE_CUSTOM_BATCH", labeled_mode=False)
    return dict(source="custom_csv", window=1, end=None, rows=len(batch), labeled_mode=False,
                status=status, metrics=metrics, decision=decision, risk=risk.model_dump(),
                model_b_status=risk.status), {}, details

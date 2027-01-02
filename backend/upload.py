"""Bounded, one- or two-part CSV ingestion. No filesystem or model artifact access."""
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
from src.features.engineer import BLOCKED
from src.monitoring.features import WEATHER
from .schemas import Feature, Risk

LIMIT = 5 * 1024 * 1024
ENVELOPE = LIMIT + 8192
TOO_LARGE = "CSV exceeds the 5 MiB limit."


async def receive(request: Request, names: tuple[str, ...] = ("file",)) -> tuple[bytes, ...]:
    """Bound even chunked requests before parsing. Require each declared field exactly once."""
    media, params = parse_options_header(request.headers.get("content-type", ""))
    boundary = params.get(b"boundary", b"")
    if media != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        raise HTTPException(422, "Expected a multipart CSV file.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > ENVELOPE * len(names):
            raise HTTPException(413, TOO_LARGE)
        body.extend(chunk)

    if not body.startswith(b"--" + boundary + b"\r\n") or body.find(b"\r\n\r\n", 0, 8192) < 0:
        raise HTTPException(422, "Invalid multipart headers.")
    headers = {}
    files = {}
    data = bytearray()
    complete = False
    field = bytearray()
    value = bytearray()

    def begin():
        if len(files) >= len(names):
            raise ValueError
        headers.clear()

    def header_end():
        name = bytes(field).lower()
        if name in headers or len(headers) >= 16 or len(field) + len(value) > 8192:
            raise ValueError
        headers[name] = bytes(value)
        field.clear()
        value.clear()

    def headers_finished():
        nonlocal data
        kind, opts = parse_options_header(headers.get(b"content-disposition", b""))
        mime, _ = parse_options_header(headers.get(b"content-type", b""))
        name = opts.get(b"name", b"").decode("ascii")
        if (kind != b"form-data" or name not in names or name in files
                or not opts.get(b"filename", b"").lower().endswith(b".csv")
                or mime not in (b"text/csv", b"application/csv")):
            raise HTTPException(422, "Each field requires a .csv file with CSV content type.")
        data = files[name] = bytearray()

    def append(chunk, start, end):
        if len(data) + end - start > LIMIT:
            raise HTTPException(413, TOO_LARGE)
        data.extend(chunk[start:end])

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
            "on_part_data": append,
            "on_end": finish,
        })
        parser.write(bytes(body))
        parser.finalize()
        if not complete or set(files) != set(names):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Malformed multipart upload.") from None
    return tuple(bytes(files[name]) for name in names)


def parse_csv(raw: bytes, *, general=False, numeric_only=False) -> pd.DataFrame:
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        names = next(rows, [])
        if general:
            names = [n.strip() for n in names]
            if any(n.casefold() in BLOCKED for n in names):
                raise HTTPException(422, "Remove cnt, instant, casual and registered from both files.")
            if (not 1 <= len(names) <= 512 or len(set(names)) != len(names)
                    or any(not n or not n.isprintable() or len(n) > 128 for n in names)):
                raise HTTPException(422, "Use 1–512 unique, printable headers of at most 128 characters.")
        elif not names or len(set(names)) != len(names) or not set(names) <= set(WEATHER):
            raise HTTPException(422, "Use distinct columns from temp, atemp, hum, windspeed only.")
        columns = {name: array("d") for name in names}
        for row in rows:
            if len(row) != len(names):
                raise ValueError
            for name, cell in zip(names, row):
                if name not in columns:
                    continue
                if cell.strip():
                    try:
                        if not cell.isascii() or "_" in cell:
                            raise ValueError
                        number = float(cell)
                    except ValueError:
                        if not general or numeric_only:
                            raise
                        del columns[name]  # Text and mixed-type columns are not numeric.
                        continue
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
    return analyze(monitor.training[list(batch)], batch, monitor, pair=False)


def compare(reference: bytes, current: bytes, monitor):
    train = parse_csv(reference, general=True)
    batch = parse_csv(current, general=True)
    names = [n for n in train if n in batch and train[n].notna().any() and batch[n].notna().any()]
    if not names:
        raise HTTPException(422, "No shared numeric columns with observed values.")
    return analyze(train[names], batch[names], monitor, pair=True)


def analyze(train, batch, monitor, *, pair):
    names = list(batch)
    reference_rows = len(train)
    report = evaluate_feature_drift(train, batch, names, [], monitor.cfg)
    details = [Feature(name=name, **values) for name, values in report["features"].items()]
    if pair:
        # Keep original labels for drift. Avoid applying UCI range rules to unrelated data.
        neutral = {n: f"feature_{i}" for i, n in enumerate(names)}
        train = train.rename(columns=neutral).dropna()
        batch = batch.rename(columns=neutral)
    quality = validate_data_quality(batch)
    valid = batch.dropna()
    scores = score_anomalies(fit_anomaly_detector(train), valid) if len(train) and len(valid) else None
    rate = scores["anomaly_rate"] if scores else None
    tested = report["summary"]["tested"]
    flags = report["summary"]["flagged"]
    missing = int(batch.isna().sum().sum())
    errors = sum(quality["out_of_range"].values())
    metrics = dict(max_psi=max((f.psi for f in details if f.psi is not None), default=None),
                   drifting_feature_count=flags, drifting_feature_share=flags/tested if tested else None,
                   missing_count=missing, missing_rate=missing/batch.size, range_error_count=errors,
                   duplicates=quality["duplicates"], scored_count=len(valid) if scores else 0, anomaly_rate=rate,
                   anomaly_count=int(scores["flags"].sum()) if scores else None)
    status = report["status"]
    decision = AlertEngine(monitor.cfg).update(status, anomaly_rate=rate if rate is not None else math.nan,
                                               missing_rate=missing/batch.size, range_error_count=errors)
    if pair:
        metrics.update(reference_rows=reference_rows,
                       reference_complete=len(train), shared_features=len(names))
    risk = Risk(status="UNAVAILABLE_CUSTOM_PAIR" if pair else "UNAVAILABLE_CUSTOM_BATCH", labeled_mode=False)
    source = "custom_pair" if pair else "custom_csv"
    return dict(source=source, source_type=source if pair else None, window=1, end=None, rows=len(batch), labeled_mode=False,
                status=status, metrics=metrics, decision=decision, risk=risk.model_dump(),
                model_b_status=risk.status), {}, details

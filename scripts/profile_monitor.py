"""Exclusive wall times for sequential labeled replays on disposable PostgreSQL."""
from collections import Counter
from contextlib import ExitStack
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
from secrets import token_hex
import sys
from time import perf_counter_ns
from unittest.mock import patch

import psycopg

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.pg_backup_restore_check import api, postgres


def profile(client, url):
    from backend import app, db, service
    from src.monitoring import features

    monitor = app.app.state.monitor
    totals = Counter()

    # One request in flight. Subtract nested spans (e.g. B inside explanation).
    def timed(fn, stage):
        @wraps(fn)
        def measure(*args, **kwargs):
            previous = sum(totals.values())
            start = perf_counter_ns()
            result = fn(*args, **kwargs)
            elapsed = perf_counter_ns() - start
            totals[stage] += elapsed - (sum(totals.values()) - previous)
            return result
        return measure

    with ExitStack() as stack:
        def instrument(obj, name, stage):
            stack.enter_context(patch.object(obj, name, timed(getattr(obj, name), stage)))

        reference = service.Monitor.reference
        lookup = timed(lambda self: reference.__get__(self, type(self)), "reference")
        stack.enter_context(patch.object(service.Monitor, "reference", property(lookup)))
        instrument(app, "record_run", "transaction_and_lock")
        instrument(db, "previous", "read")
        instrument(db, "insert_run", "insert")
        instrument(monitor, "evaluate", "other_evaluation")
        instrument(service, "scenarios", "scenarios")
        instrument(service, "build_features", "features")
        instrument(features, "evaluate_feature_drift", "drift")
        instrument(features, "ks_test", "prediction_ks")
        instrument(features, "score_anomalies", "isolation")
        instrument(service.AlertEngine, "update", "alert")
        instrument(service, "explain_risk", "explanation")
        instrument(app.app.state.hooks, "notify", "webhook")
        instrument(client, "post", "http")

        def replay():
            response = client.post("/monitor/run", json=dict(
                scenario="normal", window=1, labeled_mode=True))
            response.raise_for_status()
            if response.json()["risk"]["status"] != "AVAILABLE":
                raise RuntimeError("Expected labeled risk")

        replay()
        print("cold reference incl. fit and training inference ms",
              round(totals["reference"] / 1e6, 6))
        instrument(monitor.reference[3], "predict", "model_a")
        instrument(monitor.model_b, "predict_proba", "model_b")
        totals.clear()
        for _ in range(20):
            replay()
        totals["total"] = sum(totals.values())
        print(json.dumps({k: round(v / 20e6, 6) for k, v in totals.items()}))

    with psycopg.connect(url) as conn:
        rows = conn.execute("""
            SELECT r.id, r.payload::jsonb - 'created_at', r.state,
                   a.id, a.run_id, a.payload::jsonb - 'created_at', a.resolved_at,
                   f.run_id, f.name, f.payload
            FROM monitoring_runs r JOIN alerts a ON a.run_id=r.id
            JOIN feature_drift_results f ON f.run_id=r.id ORDER BY r.id, f.name
        """).fetchall()
        if len(rows) != 21 * 7 or len({row[0] for row in rows}) != 21:
            raise RuntimeError("Unexpected persistence counts")
        print("normalized rows", hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest())


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith("DRIFTWATCH_"):
            del os.environ[key]
    os.environ.update(OMP_NUM_THREADS="1", DRIFTWATCH_API_KEY=token_hex(24))
    with postgres() as (_, _, url):
        os.environ["DATABASE_URL"] = url
        with api() as (client, _):
            profile(client, url)

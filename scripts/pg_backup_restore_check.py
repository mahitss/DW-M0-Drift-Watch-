"""Run from repository root. Only destroys a database created in a fresh container."""
import argparse
import asyncio
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
import sys
from threading import Thread
import time

import httpx
import psycopg
import uvicorn

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.load_test import benchmark


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


@contextmanager
def postgres():
    password = token_hex(24)
    os.environ["POSTGRES_PASSWORD"] = password
    cid = docker("run", "--rm", "-d", "-e", "POSTGRES_PASSWORD",
                 "-p", "127.0.0.1::5432", "postgres:16-alpine")
    try:
        def pg(tool, *args):
            return docker("exec", cid, tool, "-U", "postgres", *args)

        for _ in range(60):
            try:
                pg("pg_isready", "-h", "127.0.0.1")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("Postgres startup timeout")
        print(docker("exec", cid, "postgres", "--version"))
        db = "drill_" + token_hex(8)
        pg("createdb", db)
        addr = docker("port", cid, "5432")
        yield pg, db, f"postgresql://postgres:{password}@{addr}/{db}"
    finally:
        docker("rm", "-fv", cid)


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        secret = os.environ["DRIFTWATCH_WEBHOOK_SECRET"].encode()
        expected = hmac.new(secret, body, "sha256").hexdigest()
        if not hmac.compare_digest(expected, self.headers.get("X-DriftWatch-Signature", "")):
            self.send_error(403)
            return
        self.send_response(204 if json.loads(body)["run_id"] == 1 else 503)
        self.end_headers()


@contextmanager
def api():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config("backend.app:app", proxy_headers=False,
                                               log_level="warning", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=90,
                              headers={"X-API-Key": os.environ["DRIFTWATCH_API_KEY"]},
                              trust_env=False) as client:
                for _ in range(1200):
                    if not thread.is_alive():
                        break
                    if server.started and client.get("/ready").status_code == 200:
                        yield client, port
                        return
                    time.sleep(.1)
                raise RuntimeError("API failed readiness")
        finally:
            server.should_exit = True
            thread.join()


def snapshot(url):
    tables = ["monitoring_runs", "feature_drift_results", "alerts",
              "model_registry", "webhook_deliveries"]
    result = {}
    with psycopg.connect(url) as conn:
        for table in tables:
            order = "1,2" if table == "feature_drift_results" else "1"
            query = psycopg.sql.SQL("SELECT * FROM {} ORDER BY " + order).format(
                psycopg.sql.Identifier(table))
            rows = conn.execute(query).fetchall()
            if not rows:
                raise RuntimeError(f"Empty {table}")
            data = json.dumps(rows, sort_keys=True).encode()
            result[table] = [len(rows), hashlib.sha256(data).hexdigest()]
        result["alerts_by_state"] = conn.execute(
            "SELECT payload->>'level', resolved_at IS NOT NULL, count(*) "
            "FROM alerts GROUP BY 1,2 ORDER BY 1,2").fetchall()
        result["queue"] = conn.execute(
            "SELECT status, last_status_code, attempts, count(*) FROM webhook_deliveries "
            "GROUP BY 1,2,3 ORDER BY 1,2,3").fetchall()
        result["sequences"] = conn.execute(
            "SELECT last_value, is_called FROM monitoring_runs_id_seq UNION ALL "
            "SELECT last_value, is_called FROM alerts_id_seq").fetchall()
    print(json.dumps(result), flush=True)
    if not ({("DELIVERED", 204, 1), ("PENDING", 503, 1)}
            <= {row[:3] for row in result["queue"]} and
            {True, False} == {row[1] for row in result["alerts_by_state"]}):
        raise RuntimeError("Incomplete recovery fixtures")
    return result


def drill(pg, db, url, seconds):
    os.environ["DATABASE_URL"] = url
    with api() as (client, port):
        files = {key: ("pair.csv", b"x,y\n" + b"1,\n,1\n" * 205, "text/csv")
                 for key in ("reference_file", "current_file")}
        for _ in range(2):
            client.post("/monitor/compare", files=files).raise_for_status()
        client.post("/alerts/1/resolve").raise_for_status()
        errors = asyncio.run(benchmark(port, os.environ, seconds)) if seconds else 0
    before = snapshot(url)
    start = time.perf_counter()
    archive = "/tmp/drill.dump"
    pg("pg_dump", "-Fc", "-f", archive, db)
    catalog = pg("pg_restore", "-l", archive)
    if "TABLE DATA public monitoring_runs" not in catalog:
        raise RuntimeError("Archive missing runs")
    print("dump + catalog seconds", round(time.perf_counter() - start, 3))
    start = time.perf_counter()
    pg("dropdb", db)
    pg("createdb", db)
    if pg("psql", "-At", "-d", db, "-c",
          "SELECT count(*) FROM pg_tables WHERE schemaname='public'") != "0":
        raise RuntimeError("Restore target is not empty")
    pg("pg_restore", "--single-transaction", "--exit-on-error", "-d", db, archive)
    print("drop + recreate + restore seconds", round(time.perf_counter() - start, 3))
    if snapshot(url) != before:
        raise RuntimeError("Restore mismatch")
    with api() as (client, _):
        page = client.get("/monitor/runs").raise_for_status().json()
        if page["total"] != before["monitoring_runs"][0]:
            raise RuntimeError("Restart mismatch")
    print("Restore and API restart passed")
    if errors:
        raise RuntimeError(f"{errors} load failures")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load", type=int, default=0, metavar="SECONDS")
    args = parser.parse_args()
    for name in list(os.environ):
        if name.startswith("DRIFTWATCH_"):
            del os.environ[name]
    for key in ("API_KEY", "READ_API_KEY", "INGEST_API_KEY", "WEBHOOK_SECRET"):
        os.environ["DRIFTWATCH_" + key] = token_hex(24)
    os.environ.update(OMP_NUM_THREADS="1", DRIFTWATCH_RATE_LIMIT_PER_MIN="600",
                      DRIFTWATCH_ALLOW_INSECURE_WEBHOOK="true")
    with postgres() as instance, HTTPServer(("127.0.0.1", 0), Receiver) as receiver:
        os.environ["DRIFTWATCH_ALERT_WEBHOOK_URL"] = f"http://127.0.0.1:{receiver.server_port}/"
        listener = Thread(target=receiver.serve_forever)
        listener.start()
        try:
            drill(*instance, args.load)
        finally:
            receiver.shutdown()
            listener.join()

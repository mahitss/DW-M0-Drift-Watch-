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
from tempfile import TemporaryDirectory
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


class PostgresTools:
    def __init__(self, cid):
        self.cid = cid

    def __call__(self, tool, *args):
        return docker("exec", self.cid, tool, "-U", "postgres", *args)

    def checksum(self, archive):
        return docker("exec", self.cid, "sha256sum", archive).split()[0]


@contextmanager
def postgres():
    password = token_hex(24)
    os.environ["POSTGRES_PASSWORD"] = password
    cid = docker("run", "--rm", "-d", "-e", "POSTGRES_PASSWORD",
                 "-p", "127.0.0.1::5432", "postgres:16-alpine")
    try:
        pg = PostgresTools(cid)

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
        actual = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        if {row[0] for row in actual} != set(tables):
            raise RuntimeError("Unexpected public table inventory")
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
        result["sequences"] = {
            table: conn.execute(psycopg.sql.SQL("SELECT last_value, is_called FROM {}").format(
                psycopg.sql.Identifier(table + "_id_seq"))).fetchone()
            for table in ("monitoring_runs", "alerts")
        }
    print(json.dumps(result), flush=True)
    if not ({("DELIVERED", 204, 1), ("PENDING", 503, 1)}
            <= {row[:3] for row in result["queue"]} and
            {True, False} == {row[1] for row in result["alerts_by_state"]}):
        raise RuntimeError("Incomplete recovery fixtures")
    return result


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def rotate(directory, keep, fetch, expected):
    # Only rotate files created by this call inside a disposable staging area.
    retained = []
    for index in range(keep + 1):
        target = directory / f"generation-{index}.dump"
        fetch(target)
        if file_digest(target) != expected:
            raise RuntimeError("Backup copy failed checksum")
        retained.append(target)
        if len(retained) > keep:
            retained.pop(0).unlink()
    if set(directory.iterdir()) != set(retained):
        raise RuntimeError("Rotation inventory mismatch")
    return retained


def seed(client):
    files = {key: ("pair.csv", b"x,y\n" + b"1,\n,1\n" * 205, "text/csv")
             for key in ("reference_file", "current_file")}
    for _ in range(2):
        client.post("/monitor/compare", files=files).raise_for_status()
    client.post("/alerts/1/resolve").raise_for_status()


def drill(pg, db, url, seconds, manifest=None, retain=0):
    os.environ["DATABASE_URL"] = url
    with api() as (client, port):
        seed(client)
        errors = asyncio.run(benchmark(port, os.environ, seconds)) if seconds else 0
    before = snapshot(url)
    start = time.perf_counter()
    archive = "/tmp/drill.dump"
    pg("pg_dump", "-Fc", "-f", archive, db)
    digest = pg.checksum(archive)
    print("archive sha256", digest)
    if retain:
        with TemporaryDirectory() as staging:
            copies = rotate(Path(staging), retain,
                            lambda path: docker("cp", f"{pg.cid}:{archive}", str(path)), digest)
            archive = "/tmp/recovered.dump"
            docker("cp", str(copies[-1]), f"{pg.cid}:{archive}")
            print("rotation", retain + 1, "copies, retained", len(copies))
    if pg.checksum(archive) != digest:
        raise RuntimeError("Recovery archive failed checksum")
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
    check_sequences(url, before)
    with api() as (client, _):
        page = client.get("/monitor/runs").raise_for_status().json()
        if page["total"] != before["monitoring_runs"][0]:
            raise RuntimeError("Restart mismatch")
    print("Restore and API restart passed")
    if errors:
        raise RuntimeError(f"{errors} load failures")
    if manifest:
        with manifest.open("x", encoding="utf-8") as out:
            json.dump(dict(archive_sha256=digest, snapshot=before, retained_simulated=retain,
                           verified=True), out, indent=2)


def check_sequences(url, before):
    with psycopg.connect(url) as conn:
        for table, (last, called) in before["sequences"].items():
            next_id = conn.execute("SELECT nextval(pg_get_serial_sequence(%s, 'id'))",
                                   (table,)).fetchone()[0]
            maximum = conn.execute(psycopg.sql.SQL("SELECT max(id) FROM {}").format(
                psycopg.sql.Identifier(table))).fetchone()[0]
            if next_id != last + int(called) or next_id <= maximum:
                raise RuntimeError(f"Unsafe sequence for {table}")
            print(table, "max", maximum, "next", next_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load", type=int, default=0, metavar="SECONDS")
    parser.add_argument("--manifest", type=Path, help="Create a new verified JSON receipt")
    parser.add_argument("--retain", type=int, default=0, help="Simulate keeping 1-10 host copies")
    args = parser.parse_args()
    if not 0 <= args.retain <= 10 or args.load < 0:
        parser.error("Invalid retention or load duration")
    if args.manifest and args.manifest.exists():
        parser.error("Manifest already exists")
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
            drill(*instance, args.load, args.manifest, args.retain)
        finally:
            receiver.shutdown()
            listener.join()

"""Two isolated Linux runners, synthetic records only. Run as a module."""
import argparse
import hashlib
from http.server import HTTPServer
import json
import os
from pathlib import Path
from secrets import token_hex
from threading import Thread

from fastapi.testclient import TestClient

from scripts.pg_backup_restore_check import (
    Receiver, check_sequences, docker, file_digest, postgres, seed, snapshot,
)


def digest(state):
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def backup(pg, db, url, path):
    from backend.app import app

    with HTTPServer(("127.0.0.1", 0), Receiver) as receiver:
        os.environ.update(DRIFTWATCH_WEBHOOK_SECRET=token_hex(24),
                          DRIFTWATCH_ALLOW_INSECURE_WEBHOOK="true",
                          DRIFTWATCH_ALERT_WEBHOOK_URL=f"http://127.0.0.1:{receiver.server_port}/")
        listener = Thread(target=receiver.serve_forever)
        listener.start()
        try:
            with TestClient(app) as client:
                seed(client)
        finally:
            receiver.shutdown()
            listener.join()
    state = snapshot(url)
    pg("pg_dump", "-Fc", "-f", "/tmp/source.dump", db)
    docker("cp", f"{pg.cid}:/tmp/source.dump", str(path))
    if pg.checksum("/tmp/source.dump") != file_digest(path):
        raise RuntimeError("Source transfer mismatch")
    return digest(state)


def restore(pg, db, url, path):
    from backend.app import app

    expected = os.environ["ARCHIVE_SHA"]
    if file_digest(path) != expected:
        raise RuntimeError("Downloaded archive mismatch")
    docker("cp", str(path), f"{pg.cid}:/tmp/recovery.dump")
    if pg.checksum("/tmp/recovery.dump") != expected:
        raise RuntimeError("Target transfer mismatch")
    if pg("psql", "-At", "-d", db, "-c",
          "SELECT count(*) FROM pg_tables WHERE schemaname='public'") != "0":
        raise RuntimeError("Expected empty target")
    pg("pg_restore", "--single-transaction", "--exit-on-error", "-d", db, "/tmp/recovery.dump")
    state = snapshot(url)
    if digest(state) != os.environ["STATE_SHA"]:
        raise RuntimeError("Restored database mismatch")
    check_sequences(url, state)
    with TestClient(app) as client:
        for route in ("/monitor/runs", "/webhooks/deliveries"):
            if client.get(route).raise_for_status().json()["total"] != 2:
                raise RuntimeError(f"API recovery failed for {route}")
    print("PASS distinct runner, archive, full state, sequences, runs and deliveries")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["backup", "restore"])
    args = parser.parse_args()
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        parser.error("Only run on GitHub-hosted runners")
    boot = file_digest(Path("/proc/sys/kernel/random/boot_id"))
    print("Runner boot fingerprint", boot)
    if args.phase == "restore" and boot == os.environ["SOURCE_BOOT"]:
        raise RuntimeError("Runner reuse")
    for name in list(os.environ):
        if name.startswith("DRIFTWATCH_"):
            del os.environ[name]
    path = Path("synthetic.dump")
    with postgres() as (pg, db, url):
        os.environ["DATABASE_URL"] = url
        if args.phase == "restore":
            restore(pg, db, url, path)
            return
        state_sha = backup(pg, db, url, path)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"boot={boot}", f"archive={file_digest(path)}", f"state={state_sha}",
              sep="\n", file=out)
    print("Source removed. Archive and state SHA-256", file_digest(path), state_sha)


if __name__ == "__main__":
    main()

"""Exercise automatic Caddy renewal against Pebble. Never contacts a public CA."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


PEBBLE = "ghcr.io/letsencrypt/pebble@sha256:0c81f05db371f436c97fb894bd6d2ab8fc9c8e2ce40f8bef8a8e15941bcd75ef"
CADDY = "caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"
HOST = "stage.driftwatch.test"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def request(port, host, context, path):
    with socket.create_connection(("127.0.0.1", port), timeout=8) as tcp:
        with context.wrap_socket(tcp, server_hostname=host) as tls:
            cert = tls.getpeercert()
            fingerprint = sha256(tls.getpeercert(binary_form=True)).hexdigest()
            authority = f"[{host}]" if ":" in host else host
            tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n".encode())
            response = http.client.HTTPResponse(tls)
            response.begin()
            return cert, fingerprint, response.status, response.read()


def rehearse(directory, stack, ipv6=False, api=False):
    # Share a network namespace so the ACME directory's localhost SAN is valid.
    network_args = ["--add-host", HOST + ":127.0.0.1"]
    if ipv6:
        network = docker("network", "create", "--ipv6", "dw-acme-" + uuid4().hex)
        stack.callback(docker, "network", "rm", network)
        network_args = ["--network", network]
    ca = docker("create", *network_args,
                "-p", "127.0.0.1::15000", "-p", "127.0.0.1::443",
                "-e", "PEBBLE_VA_NOSLEEP=1", "-e", "PEBBLE_WFE_NONCEREJECT=0",
                PEBBLE, "-config", "/drill.json")
    stack.callback(docker, "rm", "-fv", ca)
    trust = directory / "ca.pem"
    docker("cp", ca + ":/test/certs/pebble.minica.pem", str(trust))
    config = directory / "config.json"
    docker("cp", ca + ":/test/config/pebble-config.json", str(config))
    settings = json.loads(config.read_text())
    settings["pebble"].update(httpPort=80, tlsPort=443)
    for profile in settings["pebble"]["profiles"].values():
        profile["validityPeriod"] = 120
    config.write_text(json.dumps(settings))
    docker("cp", str(config), ca + ":/drill.json")
    docker("start", ca)
    management, https = [int(docker("port", ca, p).split(":")[-1]) for p in ("15000", "443")]
    bootstrap = ssl.create_default_context(cafile=str(trust))
    for _ in range(30):
        try:
            _, _, status, root = request(management, "localhost", bootstrap, "/roots/0")
            if status == 200:
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Pebble root unavailable")
    verifier = ssl.create_default_context(cadata=root.decode())
    caddy_dir = Path(__file__).resolve().parents[1] / "ops/caddy"
    base = (caddy_dir / "Caddyfile").read_text()
    site = "{$DW_API_DOMAIN} {"
    if base.count(site) != 1:
        raise RuntimeError("Unexpected Caddyfile")
    issuer = """
    tls {
        issuer acme https://localhost:14000/dir {
            trusted_roots /probe/ca.pem
        }
    }"""
    host = HOST
    env_name = "DW_API_DOMAIN"
    if ipv6:
        host = docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.GlobalIPv6Address}}{{end}}", ca)
        if not host:
            raise RuntimeError("Docker did not assign IPv6")
        env_name = "DW_STAGING_IPV6"
        template = (caddy_dir / "Caddyfile.ipv6").read_text()
        public_ca = "https://acme-v02.api.letsencrypt.org/directory"
        if template.count(public_ca) != 1:
            raise RuntimeError("Unexpected staging issuer")
        config_text = template.replace(public_ca, "https://localhost:14000/dir").replace(
            "profile shortlived", "trusted_roots /probe/ca.pem\n\t\t\tprofile shortlived")
        config_text = config_text.replace("{\n", "{\n\trenew_interval 5s\n", 1)
        if api:
            # Only the local rehearsal exposes health. Keep the public probe unchanged.
            root_dir = caddy_dir.parents[1]
            mounts = []
            for path in ("artifacts/model_a.joblib", "artifacts/model_b.joblib", "data/raw/hour.csv"):
                source = (root_dir / path).resolve(strict=True)
                mounts.extend(["-v", f"{source}:/app/{path}:ro"])
            service = docker(
                "run", "-d", "--pull=never", "--network", "container:" + ca,
                "-e", "DRIFTWATCH_API_KEY=" + secrets.token_hex(32),
                "-e", "DATABASE_URL=sqlite:////tmp/drill.db", *mounts,
                "driftwatch:1.8.0-rc1", "uvicorn", "backend.app:app",
                "--host", "127.0.0.1", "--port", "8000", "--no-access-log",
            )
            stack.callback(docker, "rm", "-fv", service)
            config_text = config_text.replace(
                "respond 404", "handle /health {\n\t\treverse_proxy 127.0.0.1:8000\n\t}\n"
                "\trespond 404")
    else:
        config_text = "{\n    renew_interval 5s\n}\n" + base.replace(site, site + issuer)
    (directory / "Caddyfile").write_text(config_text)
    edge = docker("run", "-d", "--network", "container:" + ca,
                  "-e", env_name + "=" + host, "-v", f"{directory}:/probe:ro",
                  CADDY, "caddy", "run", "--config", "/probe/Caddyfile")
    stack.callback(docker, "rm", "-fv", edge)
    if docker("inspect", "-f", "{{.State.Running}}", edge) != "true":
        raise RuntimeError("Caddy failed to start: " + subprocess.check_output(
            ["docker", "logs", "--tail", "1", edge], stderr=subprocess.STDOUT, text=True))
    first = None
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            cert, fingerprint, status, _ = request(https, host, verifier, "/metrics")
        except (OSError, http.client.HTTPException):
            time.sleep(3)
            continue
        if status != 404:
            raise RuntimeError("Unexpected public metrics route")
        serial, expiry = cert["serialNumber"], ssl.cert_time_to_seconds(cert["notAfter"])
        if first is None or serial != first[0]:
            if api:
                leaf, _, code, body = request(https, host, verifier, "/health")
                if code == 502 or leaf["serialNumber"] != serial:
                    time.sleep(2)
                    continue
                if code != 200 or json.loads(body) != dict(
                    status="ok", model_a=True, model_b=True, dataset=True,
                    auth_enabled=True, webhook_enabled=False,
                ):
                    raise RuntimeError("Unexpected DriftWatch health response")
                print("GET /health", code, body.decode(), flush=True)
            if ipv6 and request(https, host, verifier, "/tls-probe")[2] != 204:
                raise RuntimeError("Staging TLS probe failed")
            print(serial, cert["notBefore"], cert["notAfter"], fingerprint, flush=True)
            if first is not None:
                if expiry <= first[1] or fingerprint == first[2]:
                    raise RuntimeError("Replacement did not extend validity")
                logs = subprocess.check_output(["docker", "logs", edge],
                                               stderr=subprocess.STDOUT, text=True)
                if not any(host in line and "certificate renewed successfully" in line
                           for line in logs.splitlines()):
                    raise RuntimeError("Missing automatic renewal event")
                print("Automatic renewal verified, /metrics returned 404")
                return
            first = serial, expiry, fingerprint
        time.sleep(3)
    raise RuntimeError("No verified renewal before timeout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ipv6", action="store_true", help="Exercise the IPv6 staging probe")
    parser.add_argument("--api", action="store_true", help="Include the local API in the IPv6 drill")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, ExitStack() as cleanup:
        rehearse(Path(tmp), cleanup, args.ipv6 or args.api, args.api)

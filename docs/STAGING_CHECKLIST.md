# DriftWatch staging and go-live checklist

Target candidate **v1.8.0-rc1**. FastAPI reports 1.8.0-rc1 and Python
package metadata normalizes it to 1.8.0rc1. Record the approved source
commit, build ID and operator in the deployment log. Use a dedicated Linux
staging host, Bash, current Docker Compose v2.24.4+ with merge tags, curl,
OpenSSL, dig and a trusted Docker administrator. Run from the checkout root.
Use separate credentials, storage and hostnames for each environment.

### Google Cloud IPv6 staging without a DNS provider

For an isolated TLS check only, use [Caddyfile.ipv6](../ops/caddy/Caddyfile.ipv6).
It exposes no application routes. Rehearse with
`python scripts/acme_rehearsal.py --ipv6`. Public deployment requires an
active eligible account. Check [free quotas](https://cloud.google.com/free/docs/free-cloud-features)
and [network rates](https://cloud.google.com/vpc/network-pricing) first.
Stop if paid activation or prepayment is required. Use an eligible
e2-micro with standard persistent disk, internal IPv4 and external IPv6,
no public IPv4 or Cloud NAT. Confirm outbound IPv6 and inbound TCP 80/443.

On the dedicated Linux VM with Docker, export DW_STAGING_IPV6 as the
canonical public IPv6 address without brackets. Preserve the data volume.
The [short-lived IP profile](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability)
requires periodic revalidation.

```bash
docker run -d --name dw-ip-probe --network host --restart unless-stopped \
  -e DW_STAGING_IPV6="${DW_STAGING_IPV6:?set public IPv6}" \
  -v "$PWD/ops/caddy/Caddyfile.ipv6:/etc/caddy/Caddyfile:ro" \
  -v dw-ip-data:/data -v dw-ip-config:/config \
  caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
```

From an independent IPv6 network, set the same variable and run twice,
at issuance and after a successful automatic renewal in the container logs.
Require a trusted chain, changed serial and fingerprint, later expiry and
HTTP 204. Never substitute a cache reset for renewal.

```bash
set -eo pipefail
openssl s_client -connect "[$DW_STAGING_IPV6]:443" -noservername \
  -verify_ip "$DW_STAGING_IPV6" -verify_return_error </dev/null |
  openssl x509 -noout -issuer -serial -dates -sha256 -fingerprint
test "$(curl -gfsS -o /dev/null -w '%{http_code}' "https://[$DW_STAGING_IPV6]/tls-probe")" = 204
```

### Separate hostname-based deployment

For a hostname you control, from an independent network capture the public leaf twice, once after
   initial issuance and again after Caddy logs automatic renewal.

   ```bash
   set -eo pipefail
   : "${DW_API_DOMAIN:?set staging hostname}"
   date -u
   openssl s_client -connect "$DW_API_DOMAIN:443" -servername "$DW_API_DOMAIN" \
     -verify_hostname "$DW_API_DOMAIN" -verify_return_error </dev/null |
     openssl x509 -noout -issuer -serial -dates -sha256 -fingerprint
   curl -fsS "https://$DW_API_DOMAIN/health"
   ```

   Require public trust, changed serial and fingerprint, later expiry and
   matching Caddy renewal logs. Preserve Caddy storage between runs. A new
   deployment or deleted certificate cache cannot establish renewal.

For a local rehearsal run `python scripts/acme_rehearsal.py` from the repo
root with Docker running. It uses a temporary copy of the edge rules,
loopback ports, a five-second renewal scan and a two-minute
[Pebble](https://github.com/letsencrypt/pebble) test certificate. No API
backend is required. This check cannot establish DNS ownership, external
reachability or public trust.

## 1. Prepare the edge

- [ ] Set the dedicated API hostname's A record to this host's public IPv4.
  Only publish AAAA if IPv6 reaches the same edge. Check public resolution.
  Forward TCP 80 and 443 to Caddy. UDP 443 is optional for HTTP/3.
  Allow outbound DNS, ACME HTTPS and approved webhook destinations.
  Restrict management access to a trusted channel. Stop any competing host
  proxy first. The [Caddyfile](../ops/caddy/Caddyfile) sends one-year HSTS
  immediately, so use a disposable staging subdomain with no HTTP fallback.
- [ ] Place approved models, metadata and hourly CSV in their normal ignored
  paths. Verify against independent approved hashes. They mount read-only.
  Reserve disk for PostgreSQL, Prometheus and Grafana. Size and monitor
  volumes independently of container memory limits.

## 2. Bootstrap secrets once

Use a clean shell without tracing. Do not paste values into a ticket or
print expanded Compose configuration. Environment variables are visible
to Docker administrators. Use a secret manager for production.

```bash
set -euo pipefail
umask 077
install -d -m 700 "$HOME/.config/driftwatch"
secrets="$HOME/.config/driftwatch/staging.env"
read -rp 'Public API hostname only: ' domain
[[ "$domain" =~ ^[A-Za-z0-9.-]+$ && "$domain" == *.* ]]
dig +short A "$domain"
dig +short AAAA "$domain"
(
  set -C
  {
    printf 'DW_API_DOMAIN=%s\n' "$domain"
    for key in POSTGRES_PASSWORD DRIFTWATCH_API_KEY DRIFTWATCH_READ_API_KEY \
      DRIFTWATCH_INGEST_API_KEY DRIFTWATCH_WEBHOOK_SECRET DRIFTWATCH_GRAFANA_PASSWORD
    do
      printf '%s=' "$key"
      openssl rand -hex 32
    done
  } > "$secrets"
)
```

- [ ] Preserve the hex format for the database URL. Only source this trusted,
  owner-only file. Add an optional shell-quoted `DRIFTWATCH_ALERT_WEBHOOK_URL`
  for a trusted public HTTPS receiver. Without a URL, no deliveries are sent.
  The API runs one retry loop per process with a 15-second default interval.
  Start with one API process. Keep HMAC validation and receiver deduplication
  by run ID enabled. The production override disables insecure webhook mode.

## 3. Validate and deploy

Repeat this block in a fresh shell when reconnecting. Use a new project
name for a separate environment. Confirm the intended Docker context first.

```bash
set -euo pipefail
set -a
source "$HOME/.config/driftwatch/staging.env"
set +a
: "${DRIFTWATCH_GRAFANA_PASSWORD:?missing Grafana password}"
dc() { docker compose -p driftwatch-stage -f docker-compose.yml -f docker-compose.prod.yml --profile observability "$@"; }
docker context show
git rev-parse HEAD
dc config --quiet
dc run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile
dc build api
docker image inspect driftwatch:1.8.0-rc1 --format '{{.Id}}'
dc up -d --wait --wait-timeout 1200
dc ps
dc logs --tail 50 caddy
```

- [ ] Only Caddy should publish ports. The optional Streamlit service uses
  `--profile dashboard` and has no public route. PostgreSQL is mandatory.
  The API waits for database health and Caddy waits for API readiness.
  Keep Caddy's /data and /config volumes across updates. Check certificate
  issuance in logs and monitor renewal and expiry. See [Caddy automatic
  HTTPS](https://caddyserver.com/docs/automatic-https).

## 4. Public and private checks

Run the public checks from an external network as well. Do not bypass
certificate checks. Expect an HTTPS redirect, valid chain and HSTS.

```bash
base="https://$DW_API_DOMAIN"
curl -sSI "http://$DW_API_DOMAIN/health" | grep -i '^location: https://'
curl -fsS -D - "$base/health"
curl -fsS "$base/ready"
openssl s_client -connect "$DW_API_DOMAIN:443" -servername "$DW_API_DOMAIN" \
  -verify_hostname "$DW_API_DOMAIN" -verify_return_error </dev/null |
  openssl x509 -noout -subject -issuer -dates -checkend 604800
test "$(curl -sS -o /dev/null -w '%{http_code}' "$base/metrics")" = 404
test "$(curl -sS -o /dev/null -w '%{http_code}' "$base/monitor/runs")" = 401
printf 'X-API-Key: %s\n' "$DRIFTWATCH_READ_API_KEY" |
  curl -fsS -H @- "$base/monitor/runs?limit=1"
```

Check the internal services from the running API. Caddy excludes metrics
from the public allowlist. Wait two scrape intervals before running this.

```bash
sleep 35
dc exec -T postgres psql -U driftwatch -d driftwatch -Atc 'SHOW server_version'
dc exec -T api python - <<'PY'
import os, httpx
with httpx.Client(trust_env=False, timeout=10) as c:
    url = "http://127.0.0.1:8000/metrics"
    assert c.get(url).status_code == 401
    r = c.get(url, headers={"X-API-Key": os.environ["DRIFTWATCH_READ_API_KEY"]})
    assert r.status_code == 200 and "driftwatch_requests_total" in r.text
    targets = c.get("http://prometheus:9090/api/v1/targets").raise_for_status().json()
    assert any(t["labels"]["job"] == "driftwatch" and t["health"] == "up"
               for t in targets["data"]["activeTargets"])
    assert c.get("http://grafana:3000/api/health").raise_for_status().json()["database"] == "ok"
    print("Metrics auth, scrape and Grafana database passed")
PY
dc exec -T grafana sh /etc/grafana/history.sh --health
```

- [ ] Confirm PostgreSQL 16.16. Inspect all five Grafana panels via private
  management access. Check a signed test delivery and a controlled retry
  with a staging receiver. Keep admin and retry operations private.

## 5. Backup and recovery

The [Python drill](../scripts/pg_backup_restore_check.py) creates and
destroys a synthetic database. It never backs up the running deployment.
For actual [PostgreSQL backups](https://www.postgresql.org/docs/16/backup-dump.html),
configure a restricted off-host SSH account, pinned host key and encrypted,
retention-managed storage. Use an SSH alias named `dw-backup` with a private
`incoming` directory and no delete rights on retained generations.

```bash
install -d -m 700 "$HOME/bin"
{
  echo '#!/usr/bin/env bash'
  echo 'set -euo pipefail'
  printf 'cd %q\n' "$PWD"
  cat <<'BACKUP'
umask 077
set -a
source "$HOME/.config/driftwatch/staging.env"
set +a
tmp=$(mktemp -d)
trap 'rm -f "$tmp/$file" "$tmp/$file.sha256"; rmdir "$tmp"' EXIT
file="stage-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose -p driftwatch-stage -f docker-compose.yml -f docker-compose.prod.yml \
  exec -T postgres pg_dump -U driftwatch -Fc driftwatch > "$tmp/$file"
cd "$tmp"
sha256sum "$file" > "$file.sha256"
scp -B "$file" "$file.sha256" dw-backup:incoming/
ssh -o BatchMode=yes dw-backup "cd incoming && sha256sum -c '$file.sha256'"
BACKUP
} > "$HOME/bin/dw-stage-backup"
chmod 700 "$HOME/bin/dw-stage-backup"
"$HOME/bin/dw-stage-backup"
```

- [ ] Confirm receipt independently. Configure the storage side to move
  verified uploads into immutable retention. Keep daily copies for 30 days
  and monthly copies for 12 months as a starting policy. Monitor missed jobs.
  Back up roles, secrets, certificates and trusted models separately.
- [ ] On a dedicated drill host with the project environment installed,
  run the synthetic check monthly. Add these lines using `crontab -e` on
  the respective hosts, adjusting paths and ensuring cron can find Docker.

```cron
15 2 * * * "$HOME/bin/dw-stage-backup"
30 4 1 * * cd "$HOME/DriftWatch" && .venv/bin/python scripts/pg_backup_restore_check.py --retain 2 --manifest "$HOME/drill-$(date +\%Y\%m\%d).json"
```

- [ ] Separately restore an actual retained copy on an isolated host with
  egress blocked, credentials separated and webhooks disabled. Validate
  the checksum against a trusted receipt, restore with `pg_restore
  --single-transaction --exit-on-error` into a fresh database, and compare
  all five tables, both sequences, queue and API reads with the backup
  snapshot. Record recovery time, data loss and approved RPO/RTO.

## 6. Rotation and release decision

- [ ] Rotate one scoped key at a time with `openssl rand -hex 32`. Update
  the protected file and clients in a maintenance window. Re-source it,
  then run `dc up -d --force-recreate api prometheus`. Check old-key rejection
  and new-key access. Coordinate HMAC rotation with the receiver and pending
  deliveries. Keep the old signing secret only for a bounded overlap.
- [ ] Changing bootstrap variables alone cannot rotate existing databases.
  Use `dc exec postgres psql -U driftwatch -d driftwatch` and interactive
  `\password driftwatch`, then synchronize the secret and recreate the API.
  Change Grafana admin credentials in Grafana and update its mounted secret.
- [ ] Before public go-live, separate the application role from PostgreSQL's
  bootstrap superuser, review [open advisories](SECURITY.md), verify host
  firewall and edge throttling, and approve capacity and recovery evidence.
  The API ignores forwarded client IPs, so the Caddy peer shares its limit.
  Do not use the benchmark's elevated rate cap as a production default.
- [ ] On failure stop external traffic with `dc stop caddy`, preserve volumes,
  restore the approved build and compatible configuration, repeat the checks
  and reopen traffic. Never use `down -v` on a persistent deployment.
  Merge, publish and tag only after explicit approval.

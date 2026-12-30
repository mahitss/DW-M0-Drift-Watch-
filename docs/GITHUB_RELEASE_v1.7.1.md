# DriftWatch v1.7.1 — Grafana first-visit fixes

This patch fixes two errors seen when opening Grafana on a new Compose volume.

- The readiness check initializes the local admin's page history before
  first use, preventing the initial 404. Existing entries are preserved.
- Grafana's native quota API reports dashboard and folder usage with
  HTTP 200 instead of 501. No new resource limits are enforced.
- The browser check creates a temporary Viewer with ordinary team membership
  so the dashboard list can search teams without a 403. It removes the
  account and team afterward.

## Upgrade

Keep your Grafana volume. Supply the current admin password through
`DRIFTWATCH_GRAFANA_PASSWORD` and keep the Prometheus read key configured.

```sh
docker compose build api
docker compose --profile observability up -d --wait --wait-timeout 1100
```

For other local accounts, initialize history before first login. Viewers
without a team may still see a team-search 403. See the
[onboarding guide](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/v1.7.1/README.md#optional-prometheus-and-grafana).

## Verification

The PostgreSQL-enabled suite passed 201/201 tests locally. DW-M025 verified
all five panels in Chromium for a fresh Viewer and admin with zero browser
or datasource errors. Frozen models and monitoring formulas are unchanged.

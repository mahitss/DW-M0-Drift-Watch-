"""Opt-in Playwright check against local Grafana after a run with finite PSI."""
import argparse
from contextlib import contextmanager
import json
import math
import os
import secrets
import subprocess
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


@contextmanager
def account(playwright, base, fresh):
    password = os.environ["DRIFTWATCH_GRAFANA_PASSWORD"]
    if not fresh:
        yield "admin", password
        return
    admin = playwright.request.new_context(base_url=base, http_credentials={
        "username": "admin", "password": password, "send": "always"})
    login = "dw-smoke-" + secrets.token_hex(8)
    secret = secrets.token_hex(24)
    created = admin.post("/api/admin/users", max_redirects=0, data={
        "login": login, "name": login, "email": login + "@example.invalid", "password": secret})
    assert created.ok, created.status
    user_id = int(created.json()["id"])
    try:
        # The dashboard list searches teams. A Viewer can read its own team.
        team = admin.post("/api/teams", data={"name": login}, max_redirects=0)
        assert team.ok, team.status
        team_id = int(team.json()["teamId"])
        try:
            member = admin.post(f"/api/teams/{team_id}/members", data={"userId": user_id})
            assert member.ok, member.status
            subprocess.run(["docker", "compose", "--profile", "observability", "exec", "-T",
                            "grafana", "sh", "/etc/grafana/history.sh", login],
                           input=(secret + "\n").encode(), check=True, timeout=45)
            yield login, secret
        finally:
            removed = admin.delete(f"/api/teams/{team_id}", max_redirects=0)
            assert removed.ok, removed.status
            print("Temporary team removed")
    finally:
        deleted = admin.delete(f"/api/admin/users/{user_id}", max_redirects=0)
        admin.dispose()
        assert deleted.ok, deleted.status
        print("Temporary account removed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="Create and remove a new local Viewer")
    args = parser.parse_args()
    dashboard = json.loads(Path("ops/grafana/dashboards/driftwatch.json").read_text())
    panels = {p["targets"][0]["expr"]: p["title"] for p in dashboard["panels"]}
    assert len(panels) == 5
    base = "http://127.0.0.1:3000"
    with sync_playwright() as playwright, account(playwright, base, args.fresh) as credentials:
        browser = playwright.chromium.launch(headless=True)
        print("Headless Chromium", browser.version)
        page = browser.new_page(viewport={"width": 1680, "height": 1200})
        page.set_default_timeout(90000)
        login = page.request.post(base + "/login", max_redirects=0, data={
            "user": credentials[0], "password": credentials[1]})
        assert login.ok, login.status
        if args.fresh:
            orgs = page.request.get(base + "/api/user/orgs").json()
            assert len(orgs) == 1 and orgs[0]["role"] == "Viewer"
            print("Fresh Viewer / first browser visit")
        errors = []
        received = set()
        quotas = set()
        histories = []

        def response(reply):
            path = urlsplit(reply.url).path
            if reply.status >= 400:
                errors.append(f"HTTP {reply.status} {path}")
            if "/user-storage/grafana-page-history:" in path and reply.request.method == "GET":
                histories.append(reply.status)
            if "/quotas.grafana.app/" in path and path.endswith("/usage") and reply.ok:
                resource = parse_qs(urlsplit(reply.url).query)["resource"][0]
                data = reply.json()
                if data["resource"] == resource and isinstance(data["usage"], int):
                    quotas.add(resource)
                    print("Quota", resource, reply.status, data["usage"])
            if path != "/api/ds/query" or not reply.ok:
                return
            results = reply.json()["results"]
            for query in reply.request.post_data_json["queries"]:
                result = results[query["refId"]]
                if result.get("error") or result.get("status", 200) >= 400:
                    errors.append("datasource error")
                    continue
                for frame in result.get("frames", []):
                    for field, values in zip(frame["schema"]["fields"], frame["data"]["values"]):
                        if field["type"] == "number" and any(
                                isinstance(v, (int, float)) and math.isfinite(v) for v in values):
                            received.add(query["expr"])

        page.on("response", response)
        page.on("console", lambda msg: errors.append("console error") if msg.type == "error" else None)
        page.on("pageerror", lambda _: errors.append("page exception"))
        page.on("requestfailed", lambda req: errors.append("datasource request failed")
                if urlsplit(req.url).path == "/api/ds/query" else None)
        page.goto(base + "/d/driftwatch/driftwatch?from=now-15m&to=now", wait_until="domcontentloaded")
        for title in panels.values():
            expect(page.get_by_role("region", name=title, exact=True)).to_be_visible(timeout=90000)
        deadline = monotonic() + 90
        while not received.issuperset(panels) and monotonic() < deadline:
            page.wait_for_timeout(250)
        page.wait_for_timeout(1500)
        for expr, title in panels.items():
            assert expr in received, f"Missing numeric query result for {title}"
            panel = page.get_by_role("region", name=title, exact=True)
            expect(panel).to_be_in_viewport()
            if title == "Requests per second":
                expect(panel.locator("canvas:visible").first).to_be_visible()
            else:
                assert any(c.isdigit() for c in panel.inner_text().replace(title, "")), title
            print("PASS", title)
        expect(page.get_by_text("No data", exact=True)).to_have_count(0)
        expect(page.locator('[aria-label="Panel error"]')).to_have_count(0)
        assert histories and all(status == 200 for status in histories), histories
        print("First history GET", histories[0])
        page.goto(base + "/dashboards", wait_until="domcontentloaded")
        deadline = monotonic() + 60
        while len(quotas) < 2 and monotonic() < deadline:
            page.wait_for_timeout(250)
        page.wait_for_timeout(1500)
        assert quotas == {"dashboards", "folders"}, quotas
        print("Browser / datasource errors", len(errors))
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()

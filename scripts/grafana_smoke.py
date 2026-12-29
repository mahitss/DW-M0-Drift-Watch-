"""Opt-in Playwright check against local Grafana after a run with finite PSI."""
import json
import math
import os
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def main():
    dashboard = json.loads(Path("ops/grafana/dashboards/driftwatch.json").read_text())
    panels = {p["targets"][0]["expr"]: p["title"] for p in dashboard["panels"]}
    assert len(panels) == 5
    base = "http://127.0.0.1:3000"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        print("Headless Chromium", browser.version)
        page = browser.new_page(viewport={"width": 1680, "height": 1200})
        page.set_default_timeout(90000)
        login = page.request.post(base + "/login", max_redirects=0, data={
            "user": "admin", "password": os.environ["DRIFTWATCH_GRAFANA_PASSWORD"]})
        assert login.ok, login.status
        errors = []
        received = set()

        def response(reply):
            path = urlsplit(reply.url).path
            if reply.status >= 400:
                errors.append(f"HTTP {reply.status} {path}")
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
        print("Browser / datasource errors", len(errors))
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()

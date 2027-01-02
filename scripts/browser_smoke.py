"""Optional Playwright smoke test. Run only against an isolated, empty Compose stack."""
import json
import os
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright


def main():
    key = os.environ["DRIFTWATCH_API_KEY"]
    api = "http://127.0.0.1:8000"
    dashboard = "http://127.0.0.1:8501"
    for url in [api + "/health", dashboard]:
        with urlopen(url, timeout=30) as response:
            print(url, response.status)
            if url.endswith("/health"):
                health = json.load(response)
                assert health["auth_enabled"] and health["status"] == "ok", health
    req = Request(api + "/monitor/runs", headers={"X-API-Key": key})
    with urlopen(req, timeout=30) as response:
        assert json.load(response)["total"] == 0, "Use an empty test database"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(90000)
        page.goto(dashboard)
        password = page.get_by_label("API key", exact=True)
        password.fill(key)
        password.press("Enter")
        expect(page.get_by_role("tab")).to_have_count(9, timeout=90000)
        page.get_by_role("tab", name="Playground").click()
        expect(page.locator('[data-testid="stPlotlyChart"]')).to_have_count(2)
        page.get_by_role("button", name="Reset to reference").click()
        page.get_by_text("No drift", exact=True).first.wait_for()
        with urlopen(req, timeout=30) as response:
            assert json.load(response)["total"] == 0
        page.get_by_role("tab", name="Data Drift").click()
        page.get_by_text("Upload Custom CSV Batch", exact=True).click()
        files = page.locator('input[type="file"]')
        files.first.set_input_files({
            "name": "weather.csv", "mimeType": "text/csv",
            "buffer": b"temp,hum\n" + b"0.98,0.4\n" * 205,
        })
        page.get_by_role("button", name="Monitor CSV").click()
        page.get_by_text("Recorded CSV run #1", exact=True).wait_for()
        print("Authenticated Chromium / 9 tabs / Playground reset / CSV run #1")
        page.get_by_role("tab", name="Live", exact=True).click()
        page.get_by_text("#1", exact=True).first.wait_for()
        stamp = page.get_by_text("Live · every 10s · Checked", exact=False).first
        expect(stamp).not_to_have_text(stamp.inner_text(), timeout=30000)
        page.get_by_text("Auto-refresh", exact=True).first.click()
        page.get_by_text("Auto-refresh paused", exact=False).first.wait_for()
        print("Live run #1 / automatic refresh / pause PASS")
        for tab, label in [("Overview", "Markdown"), ("Alerts", "JSON"), ("Alerts", "PDF")]:
            page.get_by_role("tab", name=tab, exact=True).click()
            panel = page.get_by_role("tabpanel").filter(visible=True)
            with page.expect_download() as saved:
                panel.get_by_role("button", name="Export " + label).click()
            if label == "PDF":
                from pypdf import PdfReader

                reader = PdfReader(saved.value.path())
                text = "\n".join(p.extract_text() for p in reader.pages)
                assert saved.value.suggested_filename == "driftwatch-1.pdf"
                assert "Drift evidence" in text and "Alert history" in text
                print(tab, saved.value.suggested_filename, "PASS")
                continue
            content = saved.value.path().read_text(encoding="utf-8")
            if label == "Markdown":
                assert "Run 1" in content and "EXPERIMENTAL" in content
            else:
                report = json.loads(content)
                assert report["run"]["rows"] == 205 and len(report["features"]) == 2
                assert report["run"]["model_b_status"] == "UNAVAILABLE_CUSTOM_BATCH"
                print("Drift", report["run"]["status"], "Alert", report["alert"]["level"])
            print(tab, saved.value.suggested_filename, "PASS")
        page.get_by_role("tab", name="Data Drift").click()
        page.get_by_text("Compare Custom Reference vs. Current CSV", exact=True).click()
        for i, offset in [(1, 0), (2, 500)]:
            files.nth(i).set_input_files({
                "name": f"sample-{i}.csv", "mimeType": "text/csv",
                "buffer": ("latency\n" + "".join(f"{offset+j}\n" for j in range(205))).encode(),
            })
        page.get_by_role("button", name="Compare CSVs").click()
        page.get_by_text("Recorded comparison #2", exact=True).wait_for()
        page.get_by_text("Model B · UNAVAILABLE_CUSTOM_PAIR · Unlabeled comparison", exact=True).wait_for()
        page.get_by_text("Wasserstein", exact=True).first.click()
        panel = page.get_by_role("tabpanel").filter(visible=True)
        panel.locator('[data-testid="stPlotlyChart"]').first.wait_for()
        panel.get_by_text("Anomalies", exact=True).wait_for()
        with urlopen(req, timeout=30) as response:
            latest = json.load(response)["items"][0]
        assert latest["source_type"] == "custom_pair" and latest["status"] == "DRIFT"
        print("CSV pair #2 / DRIFT / Wasserstein chart / anomaly summary PASS")
        assert page.locator('[data-testid="stException"]').count() == 0
        browser.close()


if __name__ == "__main__":
    main()

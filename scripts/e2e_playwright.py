"""Playwright smoke of every page on the DEPLOYED app + one UI-driven workflow; screenshots to docs/screenshots/.

Bearer (OAuth profile) is added by context.route only for the app host, so third-party requests carry no token.
Fails on any console error / page error coming from the app.
"""
import json, pathlib, subprocess, sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = "https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com"
HOST = urlparse(APP).netloc
TOK = subprocess.run(["sh", str(ROOT / "scripts" / "token.sh")], capture_output=True, text=True, check=True).stdout.strip()
SHOTS = ROOT / "docs" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)
PAGES = [("how-it-works", "page-how-it-works", "where-it-runs"), ("", "page-readiness", "readiness-verdict"), ("submit", "page-submit", "submissions-table"),
         ("exceptions?submission=FIN-2026-09-V1", "page-exceptions", "issues-table"), ("mappings", "page-mappings", "repo-table"),
         ("kpis", "page-kpis", "kpi-SALES"), ("demand-financial", "page-demand-financial", "dvf-tiles"),
         ("demand-financial?tab=quarterly", "page-demand-financial", "quarterly-table"), ("plan-evolution", "page-plan-evolution", "waterfall"),
         ("base-npi", "page-base-npi", "npi-comparisons"), ("base-npi?tab=adj&franchise=MSNT", "page-base-npi", "adj-tiles"),
         ("dq", "page-dq", "dq-checks"), ("monitoring", "page-monitoring", "mon-datasets"), ("notifications", "page-notifications", "outbox"),
         ("data-model", "page-data-model", "erd-canvas"), ("admin", "page-admin", "audit-log")]


def main():
    errors, results = [], []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        ctx = b.new_context(viewport={"width": 1600, "height": 1000})

        def route(r):
            if urlparse(r.request.url).netloc == HOST:
                r.continue_(headers={**r.request.headers, "authorization": f"Bearer {TOK}"})
            else:
                r.continue_()
        ctx.route("**/*", route)
        page = ctx.new_page()
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text} @ {page.url}"))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} @ {page.url}"))
        for path, testid, marker in PAGES:
            page.goto(f"{APP}/{path}", wait_until="domcontentloaded")
            page.get_by_test_id(testid).wait_for(timeout=60000)
            page.get_by_test_id(marker).first.wait_for(timeout=90000)
            page.wait_for_timeout(1200)
            pill = page.get_by_test_id("source-pill").first.inner_text() if page.get_by_test_id("source-pill").count() else "-"
            name = (path.split("?")[0] or "readiness") + ("-" + path.split("?")[1].split("&")[0].replace("=", "-") if "?" in path else "")
            page.screenshot(path=str(SHOTS / f"{name}.png"), style='div[aria-live="polite"]{display:none!important}')
            results.append((path or "/", pill))
            print(f"OK   /{path:45s} source={pill}", flush=True)
        # ER explorer: zoom levels
        page.goto(f"{APP}/data-model", wait_until="domcontentloaded")
        page.get_by_test_id("erd-canvas").wait_for(timeout=60000)
        for lvl in ("Domains", "Entities", "Columns"):
            page.get_by_role("radio", name=lvl).click()
            page.wait_for_timeout(1500)
            page.screenshot(path=str(SHOTS / f"data-model-{lvl.lower()}.png"))
        print("OK   ER explorer levels Domains / Entities / Columns", flush=True)
        # UI workflow: Finance submitter re-uploads the already-published corrected pack -> duplicate detection
        page.goto(f"{APP}/submit", wait_until="domcontentloaded")
        page.evaluate("localStorage.setItem('uc13.viewAs', 'FINANCE_SUBMITTER')")
        page.reload(wait_until="domcontentloaded")
        page.get_by_test_id("upload-file").wait_for(timeout=60000)
        page.get_by_test_id("identity").filter(has_text="Viewing as Finance submitter").wait_for(timeout=30000)
        page.get_by_test_id("upload-period").select_option("2026-09")
        page.get_by_test_id("upload-file").set_input_files(str(ROOT / "app" / "samples" / "FY26_P09_Finance_Pack_v2_corrected.xlsx"))
        page.get_by_test_id("upload-submit").click()
        page.get_by_text("Open the exception report").wait_for(timeout=120000)
        page.screenshot(path=str(SHOTS / "submit-duplicate-upload.png"))
        page.get_by_text("Open the exception report").click()
        page.get_by_test_id("issues-table").filter(has_text="Duplicate submission").wait_for(timeout=60000)
        page.screenshot(path=str(SHOTS / "exceptions-duplicate.png"), style='div[aria-live="polite"]{display:none!important}')
        sid = page.get_by_test_id("exc-submission").input_value()
        print(f"OK   UI workflow: duplicate re-upload -> {sid} rejected with 'Duplicate submission'", flush=True)
        page.evaluate("localStorage.removeItem('uc13.viewAs')")
        b.close()
    app_errors = [e for e in errors if HOST in e or "pageerror" in e]
    print(json.dumps({"pages": len(results), "console_errors": app_errors}, indent=1))
    if app_errors:
        sys.exit(1)


if __name__ == "__main__":
    main()

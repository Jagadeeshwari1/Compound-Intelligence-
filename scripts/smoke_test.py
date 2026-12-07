"""Browser smoke test: drives every major workflow of a running Compound Intelligence app.

Use it against a local server or the deployed URL:

    pip install -r requirements-dev.txt && python -m playwright install chromium
    python scripts/smoke_test.py http://localhost:8501
    python scripts/smoke_test.py https://<your-app>.streamlit.app

It changes demo data the way a visitor would (assigns an alert, adds a note, logs one
estimate, uploads one small synthetic CSV), so pass --restore to finish by putting the demo
data back (Audit Trail & Admin → Restore the demo data). Exit code 0 means every step
passed. Screenshots of each step are written to smoke_screenshots/.
"""
from __future__ import annotations

import argparse
import io
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PwTimeout

STEPS: list[tuple[str, bool, str]] = []


def step(name: str):
    def wrap(fn):
        def run(page: Page, *a, **kw):
            t0 = time.time()
            try:
                fn(page, *a, **kw)
                if page.locator('[data-testid="stException"]').count():
                    raise AssertionError("the page shows a Python error")
                STEPS.append((name, True, f"{time.time() - t0:.1f} s"))
            except (AssertionError, PwTimeout) as exc:
                STEPS.append((name, False, str(exc).splitlines()[0][:160]))
            finally:
                SHOTS.mkdir(exist_ok=True)
                page.screenshot(path=SHOTS / f"{len(STEPS):02d}.png", full_page=True)
        return run
    return wrap


SHOTS = Path("smoke_screenshots")


def see(page: Page, text: str, timeout: float = 60) -> None:
    page.get_by_text(text, exact=False).filter(visible=True).first.wait_for(
        timeout=timeout * 1000)


def tab(page: Page, name: str) -> None:
    """Open a tab; retry while a page rerun swallows the click."""
    loc = page.get_by_role("tab", name=name).first
    for _ in range(5):
        page.wait_for_timeout(1000)
        loc.click()
        page.wait_for_timeout(1000)
        if loc.get_attribute("aria-selected") == "true":
            return
    raise AssertionError(f"tab {name!r} did not open")


def go(page: Page, label: str) -> None:
    page.locator('[data-testid="stSidebar"]').get_by_text(label, exact=True).click()
    page.wait_for_timeout(1500)


@step("App opens on the Executive overview with the disclaimer")
def open_app(page: Page, url: str) -> None:
    page.goto(url, wait_until="domcontentloaded")
    frame_wait = 240 if "streamlit.app" in url else 120     # first start unpacks the demo
    see(page, "Independent prototype with synthetic data", frame_wait)
    see(page, "not affiliated", 10)
    see(page, "areas need action", frame_wait)
    see(page, "Needs attention first")


@step("Overview drill-down: Inventory records, then the filtered alerts")
def overview_drill(page: Page) -> None:
    go(page, "📊  Executive overview")
    see(page, "areas need action")
    page.get_by_role("button", name="Details").nth(3).click()        # 4th tile: Inventory
    see(page, "Stock by material")
    see(page, "RM-CR-W")
    page.get_by_role("button", name="Open Alerts →").click()
    see(page, "Why this alert was raised")


@step("Executive report downloads as an Excel workbook")
def exec_report(page: Page) -> None:
    go(page, "📊  Executive overview")
    see(page, "Reports")
    page.get_by_role("button", name="Prepare the executive report").click()
    with page.expect_download(timeout=90_000) as dl:
        page.get_by_role("button", name="Download (Excel)").click()
    data = Path(dl.value.path()).read_bytes()
    assert data[:2] == b"PK", "the report is not an Excel file"
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames[:3] == ["About", "Summary", "Needs attention"], wb.sheetnames[:3]


@step("Operations dashboard: KPIs, insights and mixers")
def operations(page: Page) -> None:
    go(page, "🏭  Operations")
    see(page, "What the numbers say")
    see(page, "Good output")
    tab(page, "Mixers")
    see(page, "MIX-02")


@step("Predictions: estimate for a batch and for typed-in values")
def predictions(page: Page) -> None:
    go(page, "🔮  Predictions")
    see(page, "Estimated hardness", 90)
    see(page, "Actual first result")
    page.get_by_text("Try your own values", exact=True).click()
    page.get_by_role("button", name="Estimate hardness").click()
    see(page, "Recorded in the prediction log")
    tab(page, "Process anomalies")
    see(page, "MIX-02")
    tab(page, "Model details")
    see(page, "Technical details (for data analysts)")


@step("Alerts: assign to a team and add an investigation note")
def alerts(page: Page) -> None:
    go(page, "🚨  Alerts")
    see(page, "Open alerts")
    see(page, "Why this alert was raised")
    page.get_by_role("button", name="Assign", exact=True).first.click()
    see(page, "assigned to")
    page.get_by_placeholder("Observation, measurement, contact made…").fill(
        "Smoke test: checked with the team.")
    page.get_by_role("button", name="Add note").click()
    see(page, "Note added.")
    tab(page, "Rules")
    see(page, "Every alert comes from one of these rules")


@step("KPI definitions cover every area")
def kpi_definitions(page: Page) -> None:
    go(page, "📖  KPI definitions")
    for heading in ("Production", "Quality", "Efficiency", "Inventory", "Equipment",
                    "Predictive", "Alerts"):
        page.get_by_role("heading", name=heading).first.wait_for()
    see(page, "Status thresholds are illustrative")


@step("Data upload: preview, load, then open the validation report")
def upload(page: Page) -> None:
    go(page, "⬆️  Data Upload")
    see(page, "Which data are you uploading?")
    csv = ("compound_code,compound_name,polymer_family,application,compound_status\n"
           f"CMP-9{int(time.time()) % 100:02d},Smoke test compound (synthetic),NR,Seals,"
           "Development\n")
    path = Path(tempfile.mkdtemp()) / "smoke_compounds.csv"
    path.write_text(csv)
    page.locator('input[type="file"]').first.set_input_files(str(path))
    see(page, "All required columns are present.")
    page.get_by_role("button", name="Check and load this file").click()
    see(page, "Processed.", 90)
    page.get_by_role("button", name="See the validation report →").click()
    see(page, "Data Validation")
    see(page, "smoke_compounds.csv")


@step("Data pages open: sources, cleaning, integration, loading status, audit")
def data_pages(page: Page) -> None:
    for label, text in (("🗂️  Data Sources", "Dataset details and templates"),
                        ("🧹  Data Cleaning", "Data Cleaning"),
                        ("🔗  Data Integration", "Relationship health"),
                        ("📈  Data Loading Status", "Data Loading Status"),
                        ("📜  Audit Trail & Admin", "Audit Trail & Admin"),
                        ("🏠  Home", "What you can do here")):
        go(page, label)
        see(page, text, 90)
        if page.locator('[data-testid="stException"]').count():
            raise AssertionError(f"{label} shows a Python error")


@step("Restore the demo data (Audit Trail & Admin)")
def restore(page: Page) -> None:
    go(page, "📜  Audit Trail & Admin")
    page.get_by_text("Administration (demo environment)", exact=True).click()
    page.get_by_label("Type RESTORE to confirm").fill("RESTORE")
    page.get_by_role("button", name="Restore the demo data").click()
    see(page, "Demo data restored", 120)
    go(page, "🚨  Alerts")
    see(page, "Open alerts")
    go(page, "🔮  Predictions")
    see(page, "Estimated hardness", 90)
    assert not page.get_by_text("Data has been loaded since these models were trained"
                                ).filter(visible=True).count(), "models still look out of date"


def main() -> int:
    ap = argparse.ArgumentParser(description="Smoke-test a running Compound Intelligence app")
    ap.add_argument("url", nargs="?", default="http://localhost:8501")
    ap.add_argument("--chrome", help="path to a Chrome/Chromium executable (optional)")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--restore", action="store_true",
                    help="finish by restoring the demo data, undoing the test's changes")
    args = ap.parse_args()
    with sync_playwright() as p:
        kw = {"headless": not args.headed}
        if args.chrome:
            kw.update(executable_path=args.chrome, args=["--no-sandbox"])
        browser = p.chromium.launch(**kw)
        page = browser.new_page(viewport={"width": 1440, "height": 1000},
                                accept_downloads=True)
        page.set_default_timeout(60_000)
        open_app(page, args.url)
        if STEPS[-1][1]:
            for fn in (overview_drill, exec_report, operations, predictions, alerts,
                       kpi_definitions, upload, data_pages):
                fn(page)
            if args.restore:
                restore(page)
        browser.close()
    width = max(len(n) for n, _, _ in STEPS)
    for name, ok, info in STEPS:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {info}")
    failed = sum(not ok for _, ok, _ in STEPS)
    print(f"\n{len(STEPS) - failed} of {len(STEPS)} steps passed. Screenshots: {SHOTS}/")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

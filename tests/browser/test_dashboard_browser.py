"""Real-browser dashboard checks (DASH-002 to DASH-026).

The suite starts an isolated offline API on a free loopback port and a temporary
SQLite database. It never uses the owner's runtime database and never calls Gemini.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from tests.api_helpers import CONFLICT, CONTRACT, MATCHING, MISREAD, OVERBILLED

pytestmark = pytest.mark.dashboard_browser

REPO_ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(base: str) -> None:
    deadline = time.time() + 20
    last_error = "no response"
    while time.time() < deadline:
        try:
            response = httpx.get(f"{base}/health", timeout=1.0)
            if response.status_code == 200:
                return
            last_error = f"status {response.status_code}"
        except httpx.HTTPError as error:
            last_error = type(error).__name__
        time.sleep(0.1)
    raise RuntimeError(f"dashboard test server did not become healthy: {last_error}")


@pytest.fixture
def dashboard_server(tmp_path: Path) -> Iterator[dict[str, str | Path]]:
    port = _free_port()
    database = tmp_path / "dashboard.db"
    env = os.environ.copy()
    env["AWRE_API_DATABASE_PATH"] = str(database)
    env["AWRE_API_MODE"] = "offline"
    env.pop("GEMINI_API_KEY", None)
    process = subprocess.Popen(
        [sys.executable, "-m", "awre.api", "--port", str(port)],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_for_health(base)
        yield {"base": base, "database": database}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture
def page(dashboard_server: dict[str, str | Path]):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        context = browser.new_context()
        opened = context.new_page()
        opened.goto(f"{dashboard_server['base']}/dashboard")
        yield opened
        context.close()
        browser.close()


def _submit_api(base: str, key: str, invoice: Path = MATCHING) -> dict:
    with invoice.open("rb") as invoice_file, CONTRACT.open("rb") as contract_file:
        response = httpx.post(
            f"{base}/api/v1/workflows",
            headers={"Idempotency-Key": key},
            files={
                "contract": ("contract.txt", contract_file, "text/plain"),
                "invoice": ("invoice.txt", invoice_file, "text/plain"),
            },
            timeout=30.0,
        )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_dash_002_and_003_overview_renders_actual_and_empty_metrics(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    base = str(dashboard_server["base"])
    page.goto(f"{base}/dashboard#/overview")
    page.get_by_test_id("empty").first.wait_for()
    assert (
        page.locator("[data-metric='Stored workflow executions']").inner_text() == "0"
    )
    assert "No stored workflow executions" in page.locator("#view").inner_text()

    _submit_api(base, "dash-overview")
    page.reload()
    page.locator("[data-metric='Stored workflow executions']").wait_for()
    assert (
        page.locator("[data-metric='Stored workflow executions']").inner_text() == "1"
    )
    assert (
        page.locator("[data-metric='Registered invoice records']").inner_text() == "1"
    )
    overview = page.locator("#view").inner_text()
    assert "Ready for human review" in overview
    assert "Not reported: idempotent replays" in overview
    assert "extraction accuracy" in overview
    assert "99%" not in overview


def test_dash_004_backend_error_state(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    page.route(
        "**/api/v1/metrics",
        lambda route: route.fulfill(
            status=503,
            content_type="application/json",
            body=json.dumps(
                {
                    "api_version": "v1",
                    "error": {
                        "code": "DATABASE_UNAVAILABLE",
                        "message": "The database is unavailable.",
                        "retryable": True,
                        "details": {},
                    },
                }
            ),
        ),
    )
    page.goto(f"{dashboard_server}/dashboard#/overview")
    page.reload()
    page.get_by_test_id("error").wait_for()
    assert "unavailable" in page.get_by_test_id("error").inner_text().lower()


def test_dash_005_loading_state(page, dashboard_server: dict[str, str | Path]) -> None:
    dashboard_server = str(dashboard_server["base"])

    page.add_init_script(
        """
        const original = window.fetch.bind(window);
        window.fetch = async (...args) => {
          if (String(args[0]).includes("/api/v1/metrics")) {
            await new Promise((resolve) => setTimeout(resolve, 1200));
          }
          return original(...args);
        };
        """
    )
    page.goto(f"{dashboard_server}/dashboard#/overview")
    page.reload()
    page.get_by_test_id("loading").wait_for()
    assert "Loading" in page.get_by_test_id("loading").inner_text()


def test_dash_006_to_010_submission_outcomes(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    page.goto(f"{dashboard_server}/dashboard#/submit")
    page.get_by_test_id("contract-file").wait_for()
    page.get_by_test_id("contract-file").set_input_files(str(CONTRACT))
    page.get_by_test_id("invoice-file").set_input_files(str(MATCHING))
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-result").wait_for()
    result = page.get_by_test_id("submission-result").inner_text()
    assert "Ready for human review" in result
    assert (
        "HTTP 200 means the workflow reached a stored, explainable conclusion" in result
    )

    page.get_by_test_id("new-key").click()
    page.get_by_test_id("invoice-file").set_input_files(str(OVERBILLED))
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-result").wait_for()
    assert "Business exception" in page.get_by_test_id("submission-result").inner_text()

    page.get_by_test_id("new-key").click()
    page.get_by_test_id("invoice-file").set_input_files(str(MISREAD))
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-result").wait_for()
    assert (
        "Source verification required"
        in page.get_by_test_id("submission-result").inner_text()
    )

    _submit_api(dashboard_server, "dash-dup-original")
    page.get_by_test_id("new-key").click()
    page.get_by_test_id("invoice-file").set_input_files(str(MATCHING))
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-result").wait_for()
    duplicate = page.get_by_test_id("submission-result").inner_text()
    assert "Duplicate blocked" in duplicate

    key = page.get_by_test_id("idempotency-key").input_value()
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-result").wait_for()
    replay = page.get_by_test_id("submission-result").inner_text()
    assert "Idempotent replay" in replay
    assert "Open the original stored workflow execution" in replay
    assert key == page.get_by_test_id("idempotency-key").input_value()


def test_dash_011_safe_retry_preserves_the_original_key(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    page.goto(f"{dashboard_server}/dashboard#/submit")
    page.get_by_test_id("contract-file").wait_for()
    page.get_by_test_id("contract-file").set_input_files(str(CONTRACT))
    page.get_by_test_id("invoice-file").set_input_files(str(MATCHING))
    original = page.get_by_test_id("idempotency-key").input_value()

    def fail_once(route):
        if not getattr(fail_once, "used", False):
            fail_once.used = True
            route.abort()
            return
        route.continue_()

    page.route("**/api/v1/workflows", fail_once)
    page.get_by_test_id("submit-documents").click()
    page.get_by_test_id("submission-error").wait_for()
    assert page.get_by_test_id("idempotency-key").input_value() == original
    page.get_by_test_id("safe-retry").click()
    page.get_by_test_id("submission-result").wait_for()
    assert page.get_by_test_id("idempotency-key").input_value() == original
    assert (
        "Ready for human review"
        in page.get_by_test_id("submission-result").inner_text()
    )


def test_dash_012_and_013_history_pagination_and_detail(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    ids = []
    for index in range(11):
        invoice = OVERBILLED if index == 10 else MATCHING
        # Each matching invoice after the first is a stored duplicate, which is still a stored row.
        data = _submit_api(dashboard_server, f"dash-page-{index}", invoice=invoice)
        ids.append(data["workflow_execution_id"])
    page.goto(f"{dashboard_server}/dashboard#/workflows")
    page.get_by_test_id("page-summary").wait_for()
    summary = page.get_by_test_id("page-summary").inner_text()
    assert "of 11 stored rows" in summary
    assert "One page is not the complete dataset" in summary
    page.get_by_test_id("next-page").click()
    page.get_by_test_id("page-summary").wait_for()
    page.get_by_role("link", name=ids[-1]).click()
    page.get_by_test_id("execution-summary").wait_for()
    assert ids[-1] in page.get_by_test_id("execution-summary").inner_text()


def test_dash_014_to_017_inspector_evidence_and_provenance(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    base = str(dashboard_server["base"])
    created = _submit_api(base, "dash-inspect")
    execution_id = created["workflow_execution_id"]
    page.goto(f"{base}/dashboard#/workflows/{execution_id}")
    page.get_by_test_id("stage-timeline").wait_for()
    timeline = page.get_by_test_id("stage-timeline").inner_text()
    assert "Completed" in timeline
    assert "elapsed" in timeline.lower()
    evidence = page.get_by_test_id("business-evidence").inner_text()
    assert "RULE-004" in evidence
    assert "1250.00" in evidence
    provenance = page.get_by_test_id("E. Contract provenance").inner_text()
    assert "SIMULATED" in provenance
    assert "offline-demo-simulated" in provenance

    over = _submit_api(base, "dash-over", invoice=OVERBILLED)
    page.goto(f"{base}/dashboard#/workflows/{over['workflow_execution_id']}")
    page.get_by_test_id("business-evidence").wait_for()
    over_text = page.get_by_test_id("business-evidence").inner_text()
    assert "1400.00" in over_text
    assert "150.00" in over_text

    conflict = _submit_api(base, "dash-conflict", invoice=CONFLICT)
    page.goto(f"{base}/dashboard#/workflows/{conflict['workflow_execution_id']}")
    page.get_by_test_id("execution-summary").wait_for()
    assert "Conflicting duplicate" in page.locator("#view").inner_text()

    database = Path(dashboard_server["database"])
    historical = _submit_api(base, "dash-historical")
    historical_id = historical["workflow_execution_id"]
    connection = sqlite3.connect(str(database), isolation_level=None)
    payload = json.loads(
        connection.execute(
            "SELECT result_json FROM workflow_executions WHERE workflow_execution_id = ?",
            (historical_id,),
        ).fetchone()[0]
    )
    payload.pop("contract_provenance", None)
    payload.pop("invoice_provenance", None)
    connection.execute(
        "DELETE FROM extraction_provenance WHERE workflow_execution_id = ?",
        (historical_id,),
    )
    connection.execute(
        "UPDATE workflow_executions SET result_json = ? WHERE workflow_execution_id = ?",
        (json.dumps(payload), historical_id),
    )
    connection.close()
    page.goto(f"{base}/dashboard#/workflows/{historical['workflow_execution_id']}")
    page.get_by_test_id("E. Contract provenance").wait_for()
    historical_text = page.get_by_test_id("E. Contract provenance").inner_text()
    assert "NOT_RECORDED" in historical_text


def test_dash_018_to_021_review_center(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    created = _submit_api(dashboard_server, "dash-review", invoice=OVERBILLED)
    review_id = created["review"]["review_item_id"]
    page.goto(f"{dashboard_server}/dashboard#/reviews")
    page.get_by_role("link", name=review_id).wait_for()
    page.get_by_role("link", name=review_id).click()
    page.get_by_test_id("review-detail").wait_for()
    page.get_by_test_id("review-disposition").select_option("ACKNOWLEDGE")
    page.get_by_test_id("review-note").fill("Seen in the dashboard.")
    page.get_by_test_id("submit-decision").click()
    page.get_by_test_id("decision-history").wait_for()
    history = page.get_by_test_id("decision-history").inner_text()
    assert "ACKNOWLEDGE" in history
    assert "UNAUTHENTICATED_LOCAL_REQUEST" in history

    httpx.post(
        f"{dashboard_server}/api/v1/reviews/{review_id}/decision",
        json={
            "disposition": "REQUEST_CORRECTION",
            "expected_version": 2,
            "note": "Changed from another client.",
        },
        timeout=10.0,
    )
    page.get_by_test_id("review-note").fill("Keep this unsent note.")
    page.get_by_test_id("review-disposition").select_option("CLOSE_CASE")
    page.get_by_test_id("submit-decision").click()
    page.get_by_role("button", name="Confirm").click()
    page.locator("#notice").filter(has_text="changed").wait_for()
    assert "changed" in page.locator("#notice").inner_text().lower()
    assert page.get_by_test_id("review-note").input_value() == "Keep this unsent note."
    assert "CORRECTION_REQUESTED" in page.get_by_test_id("review-detail").inner_text()


def test_dash_022_exact_decimal_presentation(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    _submit_api(dashboard_server, "dash-amount")
    page.goto(f"{dashboard_server}/dashboard#/invoices")
    page.locator("[data-exact-amount='1250.00']").wait_for()
    assert page.locator("[data-exact-amount='1250.00']").inner_text() == "1250.00"


def test_dash_023_untrusted_content_is_rendered_as_text(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    hostile = "<img src=x onerror=alert(1)>.txt"
    page.goto(f"{dashboard_server}/dashboard#/submit")
    page.get_by_test_id("contract-file").wait_for()
    page.get_by_test_id("contract-file").set_input_files(
        {"name": hostile, "mimeType": "text/plain", "buffer": CONTRACT.read_bytes()}
    )
    page.get_by_test_id("invoice-file").set_input_files(str(MATCHING))
    assert hostile in page.get_by_test_id("contract-preview").inner_text()
    assert page.locator("img").count() == 0

    created = _submit_api(dashboard_server, "dash-xss", invoice=OVERBILLED)
    review_id = created["review"]["review_item_id"]
    page.goto(f"{dashboard_server}/dashboard#/reviews/{review_id}")
    page.get_by_test_id("review-note").fill("<script>window.__awreXss=1</script>")
    page.get_by_test_id("submit-decision").click()
    page.get_by_test_id("decision-history").wait_for()
    assert (
        "<script>window.__awreXss=1</script>"
        in page.get_by_test_id("decision-history").inner_text()
    )
    assert page.evaluate("window.__awreXss === undefined")


def test_demo_010_dashboard_names_samples_and_execution_paths(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    base = str(dashboard_server["base"])
    page.goto(f"{base}/dashboard#/submit")
    samples = page.get_by_test_id("sample-documents")
    samples.wait_for()
    text = samples.inner_text()
    assert "matching-invoice-001.txt" in text
    assert "amount-discrepancy-invoice-001.txt" in text
    assert "api-demo-misread-total-001.txt" in text
    assert "Dashboard submissions call FastAPI directly" in text
    assert "They do not pass through n8n" in text
    page.goto(f"{base}/dashboard#/system")
    page.get_by_text("Dashboard -> FastAPI -> AWRE -> SQLite").wait_for()
    body = page.locator("body").inner_text()
    assert "External caller -> n8n -> FastAPI -> AWRE -> SQLite" in body
    assert page.get_by_role("button", name="Approve").count() == 0
    assert page.get_by_role("button", name="Pay").count() == 0


def test_dash_024_no_approval_or_payment_interface(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    page.goto(f"{dashboard_server}/dashboard#/overview")
    body = page.locator("body").inner_text()
    assert "Human review only. No financial approval or payment execution." in body
    assert page.get_by_role("button", name="Approve").count() == 0
    assert page.get_by_role("button", name="Pay").count() == 0


def test_dash_025_keyboard_navigation(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    page.goto(f"{dashboard_server}/dashboard#/overview")
    page.keyboard.press("Tab")
    focused = page.evaluate(
        "document.activeElement && document.activeElement.className"
    )
    assert focused == "skip-link" or page.locator(".nav a").first.is_visible()
    page.locator(".nav a[data-nav='submit']").focus()
    page.keyboard.press("Enter")
    page.get_by_test_id("submit-documents").wait_for()


def test_dash_026_responsive_layout(
    page, dashboard_server: dict[str, str | Path]
) -> None:
    dashboard_server = str(dashboard_server["base"])
    for width, height in ((1280, 800), (768, 1024), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{dashboard_server}/dashboard#/overview")
        page.locator(".nav").wait_for()
        overflow = page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"
        )
        assert overflow, f"horizontal overflow at {width}x{height}"
        assert page.locator(".nav a").count() == 6


def test_dash_016_live_standin_provenance(tmp_path: Path) -> None:
    port = _free_port()
    env = os.environ.copy()
    env["AWRE_API_DATABASE_PATH"] = str(tmp_path / "standin.db")
    env["AWRE_API_MODE"] = "offline"
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "from tests.dashboard_live_standin import LiveStandInProvider\n"
                "from awre.api import ApiSettings, create_app\n"
                "import uvicorn, os\n"
                "from pathlib import Path\n"
                "settings = ApiSettings(database_path=Path(os.environ['AWRE_API_DATABASE_PATH']))\n"
                "app = create_app(settings, provider_factory=lambda s: LiveStandInProvider())\n"
                f"uvicorn.run(app, host='127.0.0.1', port={port}, log_level='warning')\n"
            ),
        ],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_for_health(base)
        created = _submit_api(base, "dash-live")
        playwright = pytest.importorskip("playwright.sync_api")
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"{base}/dashboard#/workflows/{created['workflow_execution_id']}")
            page.get_by_test_id("E. Contract provenance").wait_for()
            text = page.get_by_test_id("E. Contract provenance").inner_text()
            assert "LIVE" in text
            assert "dashboard-live-standin" in text
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)

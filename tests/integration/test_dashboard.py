"""Dashboard route, assets, headers and distribution checks (DASH-001, DASH-023, DASH-027).

These tests use the real FastAPI application and a temporary SQLite database.
They do not launch a browser. Browser execution is the explicit dashboard_browser suite.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from tests.api_helpers import ApiEnv, submit

STATIC_ROOT = (
    Path(__file__).resolve().parents[2] / "src" / "awre" / "dashboard" / "static"
)
JS_ROOT = STATIC_ROOT / "js"


def test_dash_001_dashboard_route_and_assets_are_served(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        page = client.get("/dashboard")
        assert page.status_code == 200
        assert "text/html" in page.headers["content-type"]
        assert "AWRE — AI Operations Center" in page.text
        assert (
            "Human review only. No financial approval or payment execution."
            in page.text
        )
        assert page.headers["content-security-policy"].startswith("default-src 'self'")
        assert page.headers["x-content-type-options"] == "nosniff"
        assert page.headers["x-frame-options"] == "DENY"

        slash = client.get("/dashboard/", follow_redirects=False)
        assert slash.status_code == 307
        assert slash.headers["location"] == "/dashboard"

        for relative in (
            "styles.css",
            "js/api.js",
            "js/app.js",
            "js/components.js",
            "js/views/overview.js",
            "js/views/submission.js",
            "js/views/workflows.js",
            "js/views/inspector.js",
            "js/views/reviews.js",
            "js/views/invoices.js",
            "js/views/system.js",
        ):
            asset = client.get(f"/dashboard/static/{relative}")
            assert asset.status_code == 200, relative
            assert asset.headers["content-security-policy"].startswith(
                "default-src 'self'"
            )


def test_dash_001_docs_remain_available_without_the_dashboard_csp(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        docs = client.get("/docs")
        assert docs.status_code == 200
        assert "content-security-policy" not in docs.headers
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["schema_version"] == 3


def test_dash_023_dashboard_scripts_do_not_use_unsafe_html_sinks() -> None:
    forbidden = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
    )
    for path in JS_ROOT.rglob("*.js"):
        source = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in source, f"{path.name} contains {token}"


def test_dash_024_dashboard_markup_has_no_approval_or_payment_action() -> None:
    html = (STATIC_ROOT / "index.html").read_text(encoding="utf-8")
    combined = html + "\n".join(
        path.read_text(encoding="utf-8") for path in JS_ROOT.rglob("*.js")
    )
    lowered = combined.lower()
    assert "approve payment" not in lowered
    assert "pay invoice" not in lowered
    assert 'data-action="approve"' not in lowered
    assert 'data-action="pay"' not in lowered
    assert "human review only. no financial approval or payment execution." in lowered


def test_dash_002_metrics_endpoint_used_by_the_dashboard_reports_stored_counts(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        empty = client.get("/api/v1/metrics").json()["data"]
        assert empty["workflow_executions_total"] == 0
        assert empty["invoice_records_total"] == 0
        assert empty["open_review_cases"] == 0
        created = submit(client, "dash-metrics")
        assert created.status_code == 200
        metrics = client.get("/api/v1/metrics").json()["data"]
        assert metrics["workflow_executions_total"] == 1
        assert metrics["invoice_records_total"] == 1
        assert metrics["open_review_cases"] == 1
        assert "extraction accuracy" in metrics["not_reported"]


def test_dash_027_wheel_includes_dashboard_static_assets(tmp_path: Path) -> None:
    import subprocess
    import sys

    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            ".",
            "--no-deps",
            "-w",
            str(wheel_dir),
        ],
        cwd=Path(__file__).resolve().parents[2],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    wheels = list(wheel_dir.glob("awre-*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0]) as archive:
        names = set(archive.namelist())
    required = {
        "awre/dashboard/static/index.html",
        "awre/dashboard/static/styles.css",
        "awre/dashboard/static/js/api.js",
        "awre/dashboard/static/js/app.js",
        "awre/dashboard/static/js/components.js",
        "awre/dashboard/static/js/views/overview.js",
        "awre/dashboard/static/js/views/submission.js",
        "awre/dashboard/static/js/views/inspector.js",
        "awre/dashboard/static/js/views/reviews.js",
    }
    missing = sorted(required - names)
    assert missing == []

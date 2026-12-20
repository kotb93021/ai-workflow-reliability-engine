"""Offline demonstration of the AWRE HTTP API (Day 003 Task 002).

Everything here is SIMULATED and OFFLINE. No live provider is called, no ``.env`` file is read,
no API key is needed, and nothing is sent outside this machine. The "AI extraction" is the closed
``offline-demo-simulated`` catalog (see ``awre.extraction.providers.offline_demo``).

Part A runs nine scenarios against the real application (in-process HTTP client) on a fresh
temporary SQLite database. Part B starts a REAL local server on 127.0.0.1 with a loopback HTTP
smoke test, including an oversize upload and a restart that keeps history. Every server this
script starts is stopped before it exits. The database lives in a temporary directory that is
deleted at the end.

Expected values below are written down as literals, independently of the implementation.

Windows (PowerShell), from the repository root with the virtual environment active:

    python scripts\\offline_api_demo.py

Requires the dependencies in ``pip install -e ".[api,dev]"``. The exit code is 0 only if every
check passed.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

try:
    import httpx
    from fastapi.testclient import TestClient

    from awre.api import ApiSettings, create_app
except ImportError as error:  # pragma: no cover - environment problem, reported plainly
    print(
        f'Missing dependency ({error.name}). Install with: pip install -e ".[api,dev]"',
        file=sys.stderr,
    )
    raise SystemExit(2) from error

SAMPLES = REPO_ROOT / "samples"
CONTRACT = SAMPLES / "contracts" / "valid-contract-001.txt"
MATCHING = SAMPLES / "invoices" / "matching-invoice-001.txt"
OVERBILLED = SAMPLES / "invoices" / "amount-discrepancy-invoice-001.txt"
MISREAD = SAMPLES / "invoices" / "api-demo-misread-total-001.txt"

BANNER = (
    "SIMULATED OFFLINE DEMO - no live API, no .env, no key, no payment, no approval"
)


class CheckFailed(AssertionError):
    pass


class Report:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def check(self, label: str, actual: Any, expected: Any) -> None:
        if actual == expected:
            self.passed += 1
            print(f"    ok    {label}: {actual!r}")
        else:
            self.failed.append(label)
            print(f"    FAIL  {label}: expected {expected!r}, got {actual!r}")

    def check_true(self, label: str, condition: bool, detail: str = "") -> None:
        self.check(label + (f" ({detail})" if detail else ""), bool(condition), True)


def files(invoice: Path | bytes = MATCHING) -> dict[str, tuple[str, bytes, str]]:
    body = invoice if isinstance(invoice, bytes) else invoice.read_bytes()
    return {
        "contract": ("contract.txt", CONTRACT.read_bytes(), "text/plain"),
        "invoice": ("invoice.txt", body, "text/plain"),
    }


def post(client: Any, key: str, invoice: Path | bytes = MATCHING) -> Any:
    return client.post(
        "/api/v1/workflows",
        files=files(invoice=invoice),
        headers={"Idempotency-Key": key},
    )


def decide(client: Any, review_item_id: str, disposition: str, version: int) -> Any:
    return client.post(
        f"/api/v1/reviews/{review_item_id}/decision",
        json={"disposition": disposition, "expected_version": version, "note": "demo"},
    )


def section(title: str) -> None:
    print(f"\n== {title}")


# ------------------------------------------------------------------------------ part A


def part_a(report: Report, workdir: Path) -> None:
    settings = ApiSettings(
        database_path=workdir / "demo.db", upload_temp_root=workdir / "uploads"
    )
    state: dict[str, Any] = {}

    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        section("1. valid new invoice")
        response = post(client, "demo-1")
        data = response.json()["data"]
        state["ready"] = data
        report.check("HTTP status", response.status_code, 200)
        report.check("outcome", data["outcome"], "READY_FOR_HUMAN_REVIEW")
        report.check(
            "review state/version",
            (data["review"]["state"], data["review"]["version"]),
            ("OPEN", 1),
        )
        report.check(
            "financial_approval / payment_action",
            (data["financial_approval"], data["payment_action"]),
            (False, False),
        )

        section(
            "2. genuine overbilling (INV-2002 bills 1400.00, contract allows 1250.00)"
        )
        response = post(client, "demo-2", OVERBILLED)
        data = response.json()["data"]
        report.check("HTTP status", response.status_code, 200)
        report.check("outcome", data["outcome"], "BUSINESS_EXCEPTION")
        report.check_true(
            "overbilling reason reported",
            "RULE-004:AMOUNT_OVERBILLED" in data["reason_codes"],
        )

        section(
            "3. wrong simulated AI extraction (INV-2090: the simulated model reports 9999.00; the document says 1250.00)"
        )
        response = post(client, "demo-3", MISREAD)
        data = response.json()["data"]
        report.check("HTTP status", response.status_code, 200)
        report.check("outcome", data["outcome"], "SOURCE_VERIFICATION_REQUIRED")
        report.check_true(
            "contradicted evidence reported",
            "invoice:EVIDENCE_CONTRADICTED" in data["reason_codes"],
        )
        report.check(
            "invoice registered", data["invoice_registered_by_this_execution"], False
        )

        section("4. exact duplicate (same invoice document, new key)")
        response = post(client, "demo-4", MATCHING)
        data = response.json()["data"]
        report.check("HTTP status", response.status_code, 200)
        report.check("outcome", data["outcome"], "DUPLICATE_BLOCKED")
        report.check("review item", data["review"], None)
        report.check(
            "invoice records", client.get("/api/v1/invoices").json()["page"]["total"], 2
        )

        section("5. idempotent replay (same key, same documents as scenario 1)")
        stored_before = client.get("/api/v1/workflows").json()["page"]["total"]
        response = post(client, "demo-1", MATCHING)
        data = response.json()["data"]
        report.check("HTTP status", response.status_code, 200)
        report.check("outcome", data["outcome"], "IDEMPOTENT_REPLAY")
        report.check(
            "original execution",
            data["original_workflow_execution_id"],
            state["ready"]["workflow_execution_id"],
        )
        report.check(
            "stored executions unchanged",
            client.get("/api/v1/workflows").json()["page"]["total"],
            stored_before,
        )

        section("6. idempotency conflict (same key as scenario 1, different invoice)")
        response = post(client, "demo-1", OVERBILLED)
        report.check("HTTP status", response.status_code, 409)
        report.check(
            "error code", response.json()["error"]["code"], "IDEMPOTENCY_KEY_CONFLICT"
        )
        report.check(
            "stored executions unchanged",
            client.get("/api/v1/workflows").json()["page"]["total"],
            stored_before,
        )

        section("7. review acknowledgement (a person saw it; this is NOT an approval)")
        item = state["ready"]["review"]["review_item_id"]
        response = decide(client, item, "ACKNOWLEDGE", 1)
        data = response.json()["data"]
        report.check("HTTP status", response.status_code, 200)
        report.check(
            "state/version",
            (data["review"]["state"], data["review"]["version"]),
            ("ACKNOWLEDGED", 2),
        )
        report.check(
            "decision flags",
            (
                data["decision"]["financial_approval"],
                data["decision"]["payment_action"],
            ),
            (False, False),
        )

        section("8. stale review version (a second reviewer still holds version 1)")
        response = decide(client, item, "CLOSE_CASE", 1)
        report.check("HTTP status", response.status_code, 409)
        report.check(
            "error code", response.json()["error"]["code"], "REVIEW_VERSION_CONFLICT"
        )
        report.check(
            "details",
            response.json()["error"]["details"],
            {
                "expected_version": 1,
                "current_version": 2,
                "current_state": "ACKNOWLEDGED",
            },
        )
        report.check(
            "state unchanged",
            client.get(f"/api/v1/reviews/{item}").json()["data"]["review"]["state"],
            "ACKNOWLEDGED",
        )

    section(
        "9. persistent history after restart (new application object, same database file)"
    )
    with TestClient(create_app(settings), raise_server_exceptions=False) as restarted:
        history = restarted.get("/api/v1/workflows").json()
        report.check(
            "stored outcomes in order",
            [entry["outcome"] for entry in history["data"]],
            [
                "READY_FOR_HUMAN_REVIEW",
                "BUSINESS_EXCEPTION",
                "SOURCE_VERIFICATION_REQUIRED",
                "DUPLICATE_BLOCKED",
            ],
        )
        detail = restarted.get(f"/api/v1/reviews/{item}").json()["data"]
        report.check(
            "review state/version",
            (detail["review"]["state"], detail["review"]["version"]),
            ("ACKNOWLEDGED", 2),
        )
        report.check(
            "decision history",
            [d["new_state"] for d in detail["decisions"]],
            ["ACKNOWLEDGED"],
        )
        metrics = restarted.get("/api/v1/metrics").json()["data"]
        report.check(
            "metrics: executions / invoices / reviews / decisions",
            (
                metrics["workflow_executions_total"],
                metrics["invoice_records_total"],
                metrics["review_items_total"],
                metrics["review_decisions_total"],
            ),
            (4, 2, 3, 1),
        )


# ------------------------------------------------------------------------------ part B


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def clean_environment(
    database: Path, nonexistent_env_file: Path, max_file_bytes: int
) -> dict[str, str]:
    """A child environment without any AWRE or provider variable, then only what the demo sets."""

    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("AWRE_", "GEMINI_", "GOOGLE_"))
    }
    env.update(
        {
            "AWRE_API_MODE": "offline",
            "AWRE_API_DATABASE_PATH": str(database),
            "AWRE_ENV_FILE": str(nonexistent_env_file),
            "AWRE_MAX_FILE_BYTES": str(max_file_bytes),
            "PYTHONPATH": str(REPO_ROOT / "src"),
        }
    )
    return env


@contextmanager
def real_server(env: dict[str, str], log_path: Path) -> Iterator[int]:
    """Start ``python -m awre.api`` on a free loopback port and ALWAYS stop it."""

    port = free_port()
    creationflags = (
        subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    )
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "awre.api",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                if process.poll() is not None:
                    raise CheckFailed(
                        f"server exited early with code {process.returncode}: {log_path.read_text(errors='replace')[-800:]}"
                    )
                try:
                    if (
                        httpx.get(
                            f"http://127.0.0.1:{port}/health", timeout=1.0
                        ).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline:
                    raise CheckFailed("server did not become healthy within 30 seconds")
                time.sleep(0.2)
            yield port
        finally:
            _stop(process)
            deadline = time.monotonic() + 5
            while port_is_open(port) and time.monotonic() < deadline:
                time.sleep(0.1)


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.send_signal(signal.SIGINT)
        process.wait(timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def part_b(report: Report, workdir: Path) -> None:
    database = workdir / "smoke.db"
    max_file_bytes = 65536
    env = clean_environment(database, workdir / "no-such.env", max_file_bytes)
    ports: list[int] = []
    review_item = ""

    section("B1. real server on 127.0.0.1 (loopback smoke test)")
    with real_server(env, workdir / "server-1.log") as port:
        ports.append(port)
        base = f"http://127.0.0.1:{port}"
        print(f"    server listening on {base}")
        health = httpx.get(f"{base}/health", timeout=10)
        report.check(
            "GET /health",
            (health.status_code, health.json()["status"], health.json()["mode"]),
            (200, "ok", "offline"),
        )
        docs = httpx.get(f"{base}/docs", timeout=10)
        report.check("GET /docs (Swagger UI)", docs.status_code, 200)
        openapi = httpx.get(f"{base}/openapi.json", timeout=10).json()
        report.check_true(
            "OpenAPI documents the workflow endpoint",
            "/api/v1/workflows" in openapi["paths"],
        )

        response = httpx.post(
            f"{base}/api/v1/workflows",
            files=files(),
            headers={"Idempotency-Key": "smoke-1"},
            timeout=30,
        )
        data = response.json()["data"]
        report.check(
            "POST /api/v1/workflows",
            (response.status_code, data["outcome"]),
            (200, "READY_FOR_HUMAN_REVIEW"),
        )
        review_item = data["review"]["review_item_id"]

        replay = httpx.post(
            f"{base}/api/v1/workflows",
            files=files(),
            headers={"Idempotency-Key": "smoke-1"},
            timeout=30,
        )
        report.check(
            "replay over HTTP",
            (replay.status_code, replay.json()["data"]["outcome"]),
            (200, "IDEMPOTENT_REPLAY"),
        )

        missing_key = httpx.post(f"{base}/api/v1/workflows", files=files(), timeout=30)
        report.check(
            "missing Idempotency-Key",
            (missing_key.status_code, missing_key.json()["error"]["code"]),
            (422, "IDEMPOTENCY_KEY_REQUIRED"),
        )

        oversize = httpx.post(
            f"{base}/api/v1/workflows",
            files=files(invoice=b"A" * 200_000),
            headers={"Idempotency-Key": "smoke-oversize"},
            timeout=30,
        )
        report.check(
            "oversize upload",
            (oversize.status_code, oversize.json()["error"]["code"]),
            (413, "REQUEST_TOO_LARGE"),
        )
        report.check(
            "oversize upload stored nothing",
            httpx.get(f"{base}/api/v1/workflows", timeout=10).json()["page"]["total"],
            1,
        )

        decision = httpx.post(
            f"{base}/api/v1/reviews/{review_item}/decision",
            json={"disposition": "ACKNOWLEDGE", "expected_version": 1},
            timeout=10,
        )
        report.check(
            "POST review decision",
            (decision.status_code, decision.json()["data"]["review"]["state"]),
            (200, "ACKNOWLEDGED"),
        )
        stale = httpx.post(
            f"{base}/api/v1/reviews/{review_item}/decision",
            json={"disposition": "CLOSE_CASE", "expected_version": 1},
            timeout=10,
        )
        report.check(
            "stale decision over HTTP",
            (stale.status_code, stale.json()["error"]["code"]),
            (409, "REVIEW_VERSION_CONFLICT"),
        )
        metrics = httpx.get(f"{base}/api/v1/metrics", timeout=10).json()["data"]
        report.check(
            "metrics over HTTP",
            (metrics["workflow_executions_total"], metrics["review_decisions_total"]),
            (1, 1),
        )

    report.check("server 1 stopped (port closed)", port_is_open(ports[0]), False)

    section("B2. restart the real server on the same database")
    with real_server(env, workdir / "server-2.log") as port:
        ports.append(port)
        base = f"http://127.0.0.1:{port}"
        history = httpx.get(f"{base}/api/v1/workflows", timeout=10).json()
        report.check(
            "history after restart",
            [e["outcome"] for e in history["data"]],
            ["READY_FOR_HUMAN_REVIEW"],
        )
        detail = httpx.get(f"{base}/api/v1/reviews/{review_item}", timeout=10).json()[
            "data"
        ]
        report.check(
            "review after restart",
            (detail["review"]["state"], detail["review"]["version"]),
            ("ACKNOWLEDGED", 2),
        )
        replay = httpx.post(
            f"{base}/api/v1/workflows",
            files=files(),
            headers={"Idempotency-Key": "smoke-1"},
            timeout=30,
        )
        report.check(
            "replay survives restart",
            replay.json()["data"]["outcome"],
            "IDEMPOTENT_REPLAY",
        )

    for index, number in enumerate(ports, start=1):
        report.check(
            f"server {index} stopped (port closed)", port_is_open(number), False
        )


# ------------------------------------------------------------------------------ main


def main() -> int:
    print(BANNER)
    report = Report()
    with tempfile.TemporaryDirectory(prefix="awre-api-demo-") as temp:
        workdir = Path(temp)
        steps: list[tuple[str, Callable[[Report, Path], None]]] = [
            ("part A", lambda r, w: part_a(r, w / "a")),
            ("part B", lambda r, w: part_b(r, w / "b")),
        ]
        for name, step in steps:
            (workdir / name[-1].lower()).mkdir()
            try:
                step(report, workdir)
            except (
                Exception
            ) as error:  # report plainly; the exit code carries the failure
                report.failed.append(f"{name} aborted: {type(error).__name__}: {error}")
                print(f"    FAIL  {name} aborted: {type(error).__name__}: {error}")
    print(f"\nchecks passed: {report.passed}   failed: {len(report.failed)}")
    for label in report.failed:
        print(f"  failed: {label}")
    print(
        "Temporary database and logs removed. Every server this script started has been stopped."
    )
    return 0 if not report.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

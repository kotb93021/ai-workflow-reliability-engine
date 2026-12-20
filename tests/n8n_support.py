"""Support for the n8n integration tests (Day 003 Task 003).

Three kinds of test use this module:

* **static** tests read the exported workflow JSON and need none of it;
* **runtime** tests (marker ``n8n_runtime``) start the real, pinned, isolated n8n installed by
  ``scripts/install_local_n8n.ps1`` and talk to its production webhook over loopback HTTP;
* a runtime test either runs the real FastAPI application with real SQLite on 127.0.0.1:8000
  (``LiveAwre``; only the extraction provider and named fault points are replaced), or an isolated
  controlled HTTP server on the same address (``StubBackend``) when a malformed or hostile backend
  reply is needed. The workflow's target URL is fixed, so both use port 8000.

Expected values live in the tests as literals or are computed with ``hashlib`` from the bytes that
were sent. They are never derived from the code path under test.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from awre.api import ApiSettings, create_app
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.offline_demo import OfflineDemoProvider
from awre.persistence import FaultInjector, open_stores

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES = REPO_ROOT / "samples"
WORKFLOW_FILE = (
    REPO_ROOT / "integrations" / "n8n" / "workflows" / "awre-document-processing.json"
)
STACK_FILE = REPO_ROOT / "integrations" / "n8n" / "stack.py"

CONTRACT = SAMPLES / "contracts" / "valid-contract-001.txt"
MATCHING = SAMPLES / "invoices" / "matching-invoice-001.txt"  # INV-2001, 1250.00
OVERBILLED = (
    SAMPLES / "invoices" / "amount-discrepancy-invoice-001.txt"
)  # INV-2002, 1400.00
CONFLICT = (
    SAMPLES / "invoices" / "conflicting-amount-invoice-001.txt"
)  # INV-2001, 1300.00
MISREAD = (
    SAMPLES / "invoices" / "api-demo-misread-total-001.txt"
)  # INV-2090, simulated misread

AWRE_HOST = "127.0.0.1"
AWRE_PORT = 8000  # the workflow's fixed, trusted target


def _load_stack() -> Any:
    spec = importlib.util.spec_from_file_location("awre_n8n_stack", STACK_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["awre_n8n_stack"] = module
    spec.loader.exec_module(module)
    return module


stack = _load_stack()


def n8n_installed() -> bool:
    config = stack.StackConfig()
    return (
        config.node_exe.is_file()
        and config.n8n_bin.is_file()
        and (config.runtime_dir / "versions.json").is_file()
    )


def free_port(start: int = 15678) -> int:
    for port in range(start, start + 200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.3)
            if probe.connect_ex((AWRE_HOST, port)) != 0:
                return port
    raise AssertionError("no free loopback port found")


def require_port_free(port: int, what: str, wait: float = 10.0) -> None:
    """Fail explicitly if something still listens on ``port``. A server that this test run closed a
    moment ago may need a short time to release the socket, so the check waits a little first."""

    deadline = time.monotonic() + wait
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            if probe.connect_ex((AWRE_HOST, port)) != 0:
                return
        if time.monotonic() > deadline:
            raise AssertionError(
                f"port {port} ({what}) is already in use; stop that process. The tests never terminate processes they did not start."
            )
        time.sleep(0.25)


# ------------------------------------------------------------------------------ providers


class RecordingProvider:
    """Wraps the real offline demo provider. Counts calls and can fail on demand."""

    name = "offline-demo-simulated"
    mode = "mock"
    model = None

    def __init__(self) -> None:
        self.inner = OfflineDemoProvider()
        self.calls = 0
        self.fail_with: Exception | None = None

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        return self.inner.generate(request)


# --------------------------------------------------------------------------- live AWRE


class LiveAwre:
    """The real FastAPI application served by uvicorn on 127.0.0.1:8000 in a background thread."""

    def __init__(
        self,
        workdir: Path,
        *,
        provider: RecordingProvider | None = None,
        faults: FaultInjector | None = None,
        max_file_bytes: int | None = None,
        busy_timeout_ms: int | None = None,
    ) -> None:
        workdir.mkdir(parents=True, exist_ok=True)
        self.db = workdir / "awre.db"
        self.provider = provider or RecordingProvider()
        options: dict[str, Any] = {}
        if max_file_bytes is not None:
            options["max_file_bytes"] = max_file_bytes
        if busy_timeout_ms is not None:
            options["busy_timeout_ms"] = busy_timeout_ms
        self.settings = ApiSettings(
            database_path=self.db, upload_temp_root=workdir / "uploads", **options
        )
        kwargs: dict[str, Any] = {"provider_factory": lambda settings: self.provider}
        if faults is not None:
            kwargs["store_factory"] = lambda: open_stores(
                self.db, faults=faults, initialize=False
            )
        self.app = create_app(self.settings, **kwargs)
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None

    def __enter__(self) -> LiveAwre:
        require_port_free(AWRE_PORT, "AWRE")
        config = uvicorn.Config(
            self.app, host=AWRE_HOST, port=AWRE_PORT, log_level="warning", lifespan="on"
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 20
        while not self.server.started:
            if time.monotonic() > deadline or not self.thread.is_alive():
                raise AssertionError("the AWRE test server did not start")
            time.sleep(0.05)
        return self

    def __exit__(self, *exc: object) -> None:
        assert self.server is not None and self.thread is not None
        self.server.should_exit = True
        self.thread.join(15)
        assert not self.thread.is_alive(), "the AWRE test server did not stop"


# -------------------------------------------------------------------------- stub backend


@dataclass
class Captured:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class StubReply:
    status: int = 200
    body: bytes = b"{}"
    content_type: str = "application/json"
    delay: float = 0.0
    drop: bool = False  # close the connection without answering


class StubBackend:
    """Controlled HTTP server standing in for AWRE on 127.0.0.1:8000. Records every request."""

    def __init__(self, reply: StubReply | Callable[[Captured], StubReply]) -> None:
        self.reply = reply
        self.requests: list[Captured] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                captured = Captured(
                    "POST",
                    self.path,
                    {k.lower(): v for k, v in self.headers.items()},
                    body,
                )
                outer.requests.append(captured)
                reply = outer.reply(captured) if callable(outer.reply) else outer.reply
                if reply.delay:
                    time.sleep(reply.delay)
                if reply.drop:
                    self.connection.close()
                    return
                try:
                    self.send_response(reply.status)
                    self.send_header("Content-Type", reply.content_type)
                    self.send_header("Content-Length", str(len(reply.body)))
                    self.end_headers()
                    self.wfile.write(reply.body)
                except OSError:
                    pass  # the client (n8n) gave up first, for example after its own timeout

            def log_message(self, *args: object) -> None:
                return

        self.httpd = ThreadingHTTPServer((AWRE_HOST, AWRE_PORT), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> StubBackend:
        require_port_free(AWRE_PORT, "stub backend")
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(10)


def v1_success(**overrides: Any) -> bytes:
    """A well-formed HTTP 200 body. Used as the base that malformed variants are derived from."""

    data: dict[str, Any] = {
        "workflow_execution_id": "stub-exec-1",
        "outcome": "READY_FOR_HUMAN_REVIEW",
        "idempotency_key": "stub",
        "idempotency_outcome": "FIRST_EXECUTION",
        "original_workflow_execution_id": None,
        "original_outcome": None,
        "reason_codes": [],
        "retry_eligible": False,
        "review": {"review_item_id": "stub-review-1", "state": "OPEN", "version": 1},
        "financial_approval": False,
        "payment_action": False,
        "provider_mode": "offline",
        "simulated": True,
    }
    data.update(overrides)
    return json.dumps({"api_version": "v1", "data": data}).encode()


# ---------------------------------------------------------------------------------- n8n


@dataclass
class N8nRuntime:
    name: str
    workflow: Path = WORKFLOW_FILE
    port: int = 0
    config: Any = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.port = self.port or free_port()
        root = REPO_ROOT / "runtime" / "n8n" / "test-state" / self.name
        self.config = stack.StackConfig(n8n_port=self.port, state_root=root)

    @property
    def webhook_url(self) -> str:
        return str(self.config.webhook_url)

    @property
    def pid(self) -> int:
        pid = stack.recorded_pid(self.config, "n8n")
        assert pid is not None, "n8n was not started by this runtime"
        return int(pid)

    def start(self) -> N8nRuntime:
        stack.start_n8n(self.config, workflow=self.workflow)
        return self

    def stop(self) -> None:
        stack.stop_n8n(self.config)

    def log_text(self) -> str:
        log = self.config.state_dir / "logs" / "n8n.log"
        return (
            log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        )


def file_part(source: Path | bytes, name: str) -> tuple[str, bytes, str]:
    data = source if isinstance(source, bytes) else source.read_bytes()
    return (name, data, "text/plain")


def submit(
    runtime: N8nRuntime,
    key: str | None,
    contract: Path | bytes | None = CONTRACT,
    invoice: Path | bytes | None = MATCHING,
    *,
    extra_files: dict[str, bytes] | None = None,
    extra_fields: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 90,
) -> httpx.Response:
    files: dict[str, tuple[str, bytes, str]] = {}
    if contract is not None:
        files["contract"] = file_part(contract, "contract.txt")
    if invoice is not None:
        files["invoice"] = file_part(invoice, "invoice.txt")
    for name, data in (extra_files or {}).items():
        files[name] = (f"{name}.txt", data, "text/plain")
    send_headers = dict(headers or {})
    if key is not None:
        send_headers["Idempotency-Key"] = key
    return httpx.post(
        runtime.webhook_url,
        files=files,
        data=extra_fields or None,
        headers=send_headers,
        timeout=timeout,
    )

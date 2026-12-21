#!/usr/bin/env python3
"""Bounded live Gemini end-to-end validation (REQ-082 to REQ-091).

Running this script with ``--live`` may consume paid Gemini API usage.

The harness refuses to generate without ``--live``. It uses an isolated loopback
API, SQLite database and n8n instance. It loads the ignored local credential
through the application configuration loader and never prints the key. There is
no mock fallback and no automatic generation retry. The generation budget is
four attempts for the whole run.

Windows (PowerShell), from the repository root::

    .\\.venv\\Scripts\\python.exe scripts\\live_end_to_end_demo.py --live --evidence docs\\verification\\evidence\\day-004-live-e2e.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "integrations" / "n8n"))

import httpx  # noqa: E402
import stack  # noqa: E402

from awre.config import load_settings  # noqa: E402

EXPECTATIONS_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "expected" / "live-end-to-end-expectations.json"
)
CONTRACT = REPO_ROOT / "samples" / "contracts" / "valid-contract-001.txt"
MATCHING = REPO_ROOT / "samples" / "invoices" / "matching-invoice-001.txt"
OVERBILLED = REPO_ROOT / "samples" / "invoices" / "amount-discrepancy-invoice-001.txt"
OWNER_STATE = REPO_ROOT / "runtime" / "n8n" / "stack"
ISOLATED_ROOT = REPO_ROOT / "runtime" / "n8n" / "live-d4t3"
AWRE_PORT = 18080
N8N_PORT = 18678
MAX_GENERATION_ATTEMPTS = 4
LIVE_MODEL = "gemini-3.8-flash"


class HarnessError(RuntimeError):
    """A live-validation condition failed. Messages never contain secrets."""


def require_live_opt_in(live: bool) -> None:
    if not live:
        raise HarnessError("refusing to run: pass --live to opt in")


def load_expectations(path: Path = EXPECTATIONS_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise HarnessError("expectations file is not an object")
    return payload


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_attempt_count(path: Path) -> int:
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8").strip()
    if text == "":
        return 0
    return int(text)


def sanitize_evidence(payload: Any) -> Any:
    """Remove secret-shaped values, raw responses and private paths from evidence."""

    if isinstance(payload, dict):
        cleaned: dict[str, Any] = {}
        for key, value in payload.items():
            lowered = str(key).lower()
            if lowered in {
                "api_key",
                "gemini_api_key",
                "authorization",
                "raw_text",
                "raw_response",
                "password",
            }:
                continue
            cleaned[str(key)] = sanitize_evidence(value)
        return cleaned
    if isinstance(payload, list):
        return [sanitize_evidence(item) for item in payload]
    if isinstance(payload, str):
        if payload.startswith("AIza") or "GEMINI_API_KEY=" in payload:
            return "[redacted]"
        if ":\\" in payload or payload.startswith("/Users/") or "/home/" in payload:
            return "[path omitted]"
        return payload
    return payload


def assert_owner_state_preserved(owner_state: Path = OWNER_STATE) -> None:
    if not owner_state.exists():
        raise HarnessError("owner stack state is missing")


def cleanup_isolated_root(root: Path = ISOLATED_ROOT) -> None:
    resolved = root.resolve()
    owner = OWNER_STATE.resolve()
    runtime = (REPO_ROOT / "runtime" / "n8n").resolve()
    if resolved == owner or owner in resolved.parents:
        raise HarnessError("refusing to delete owner runtime state")
    if runtime not in resolved.parents and resolved != runtime:
        raise HarnessError("refusing to delete a path outside the isolated runtime")
    if resolved.exists():
        shutil.rmtree(resolved)


def live_configuration_status() -> dict[str, Any]:
    settings = load_settings()
    return {
        "provider": settings.provider,
        "enable_live_llm": settings.enable_live_llm,
        "model": settings.gemini_model,
        "key_present": settings.gemini_api_key_present,
    }


def require_live_configuration() -> None:
    status = live_configuration_status()
    missing = [
        name
        for name, present in (
            ("GEMINI_API_KEY", status["key_present"]),
            ("GEMINI_MODEL", bool(status["model"])),
        )
        if not present
    ]
    if missing:
        raise HarnessError(
            "refusing to run: live configuration is incomplete "
            f"(missing: {', '.join(missing)})"
        )


def lookup_model_metadata(model: str) -> dict[str, Any]:
    """Metadata lookup. This is not a generation request."""

    settings = load_settings()
    if not settings.gemini_api_key_present:
        raise HarnessError("refusing to run: GEMINI_API_KEY is not configured")
    from google import genai

    try:
        client = genai.Client(api_key=settings.gemini_api_key)
        info = client.models.get(model=model)
    except Exception as error:
        raise HarnessError(
            f"model metadata lookup failed ({type(error).__name__})"
        ) from error
    name = getattr(info, "name", None)
    actions = getattr(info, "supported_actions", None)
    return {
        "requested_model": model,
        "name": None if name is None else str(name),
        "supported_actions": None
        if actions is None
        else [str(item) for item in actions],
        "generation_request": False,
    }


def _http_json(url: str, timeout: float = 10) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise HarnessError("HTTP response was not a JSON object")
    return payload


def _wait_until(predicate: Any, label: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.3)
    raise HarnessError(f"{label} did not become ready")


def _minimal_system_environment() -> dict[str, str]:
    keep = (
        "SYSTEMROOT",
        "SystemRoot",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
    )
    return {key: os.environ[key] for key in keep if key in os.environ}


def start_live_api(
    *,
    database: Path,
    counter_path: Path,
    port: int,
    log_path: Path,
) -> subprocess.Popen[bytes]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    database.parent.mkdir(parents=True, exist_ok=True)
    (database.parent / "tmp-awre").mkdir(parents=True, exist_ok=True)
    env = _minimal_system_environment()
    env.update(
        {
            "PATH": os.environ.get("SystemRoot", r"C:\Windows") + r"\System32",
            "TEMP": str(database.parent / "tmp-awre"),
            "TMP": str(database.parent / "tmp-awre"),
            "PYTHONUTF8": "1",
            "AWRE_API_MODE": "gemini",
            "AWRE_PROVIDER": "gemini",
            "AWRE_ENABLE_LIVE_LLM": "true",
            "GEMINI_MODEL": LIVE_MODEL,
            "AWRE_API_DATABASE_PATH": str(database),
            "AWRE_GENERATION_BUDGET": str(MAX_GENERATION_ATTEMPTS),
            "AWRE_GENERATION_COUNTER_PATH": str(counter_path),
        }
    )
    log_file = log_path.open("ab")
    process = subprocess.Popen(  # noqa: S603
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
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    process._awre_log = log_file  # type: ignore[attr-defined]
    try:
        _wait_until(
            lambda: _api_ready(port, mode="gemini"),
            "the isolated live API",
            40,
        )
    except HarnessError:
        stop_process(process)
        raise
    return process


def start_offline_api(
    *,
    database: Path,
    port: int,
    log_path: Path,
) -> subprocess.Popen[bytes]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    (database.parent / "tmp-awre").mkdir(parents=True, exist_ok=True)
    env = _minimal_system_environment()
    env.update(
        {
            "PATH": os.environ.get("SystemRoot", r"C:\Windows") + r"\System32",
            "TEMP": str(database.parent / "tmp-awre"),
            "TMP": str(database.parent / "tmp-awre"),
            "PYTHONUTF8": "1",
            "AWRE_API_MODE": "offline",
            "AWRE_API_DATABASE_PATH": str(database),
            "AWRE_ENV_FILE": str(database.parent / "no-such.env"),
        }
    )
    log_file = log_path.open("ab")
    process = subprocess.Popen(  # noqa: S603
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
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    process._awre_log = log_file  # type: ignore[attr-defined]
    try:
        _wait_until(
            lambda: _api_ready(port, mode="offline"),
            "the isolated offline API",
            40,
        )
    except HarnessError:
        stop_process(process)
        raise
    return process


def _api_ready(port: int, *, mode: str) -> bool:
    try:
        payload = _http_json(f"http://127.0.0.1:{port}/health")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, HarnessError):
        return False
    return payload.get("status") == "ok" and payload.get("mode") == mode


def stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
    log_file = getattr(process, "_awre_log", None)
    if log_file is not None:
        log_file.close()


def submit_webhook(
    webhook_url: str,
    *,
    key: str,
    contract: Path,
    invoice: Path,
    timeout: float = 180,
) -> tuple[int, dict[str, Any] | None, float]:
    started = time.perf_counter()
    response = httpx.post(
        webhook_url,
        files={
            "contract": ("contract.txt", contract.read_bytes(), "text/plain"),
            "invoice": ("invoice.txt", invoice.read_bytes(), "text/plain"),
        },
        headers={"Idempotency-Key": key},
        timeout=timeout,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    body: dict[str, Any] | None
    try:
        parsed = response.json()
        body = parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        body = None
    return response.status_code, body, elapsed_ms


def fetch_workflow(port: int, execution_id: str) -> dict[str, Any]:
    payload = _http_json(f"http://127.0.0.1:{port}/api/v1/workflows/{execution_id}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise HarnessError("workflow detail did not contain a data object")
    return data


def audit_database(database: Path) -> dict[str, Any]:
    uri = database.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.row_factory = sqlite3.Row
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = [
            dict(row) for row in connection.execute("PRAGMA foreign_key_check")
        ]
        counts = {
            "invoice_records": _count(connection, "invoice_records"),
            "deduplication_executions": _count(connection, "deduplication_executions"),
            "workflow_executions": _count(connection, "workflow_executions"),
            "workflow_events": _count(connection, "workflow_events"),
            "review_items": _count(connection, "review_items"),
            "review_states": _count(connection, "review_states"),
            "extraction_provenance": _count(connection, "extraction_provenance"),
        }
        invoices = [
            {
                "invoice_id": row["invoice_id"],
                "vendor_name": row["vendor_name"],
                "total_amount": row["total_amount"],
                "currency": row["currency"],
                "content_sha256": row["content_sha256"],
                "typeof_total_amount": connection.execute(
                    "SELECT typeof(total_amount) FROM invoice_records WHERE record_id = ?",
                    (row["record_id"],),
                ).fetchone()[0],
            }
            for row in connection.execute(
                "SELECT record_id, invoice_id, vendor_name, total_amount, currency, "
                "content_sha256 FROM invoice_records ORDER BY rowid"
            )
        ]
        for invoice in invoices:
            Decimal(str(invoice["total_amount"]))
        workflows = [
            {
                "workflow_execution_id": row["workflow_execution_id"],
                "idempotency_key": row["idempotency_key"],
                "routing_outcome": row["routing_outcome"],
                "contract_sha256": row["contract_sha256"],
                "invoice_sha256": row["invoice_sha256"],
                "financial_approval": row["financial_approval"],
                "payment_action": row["payment_action"],
            }
            for row in connection.execute(
                "SELECT workflow_execution_id, idempotency_key, routing_outcome, "
                "contract_sha256, invoice_sha256, financial_approval, payment_action "
                "FROM workflow_executions ORDER BY rowid"
            )
        ]
        provenance = [
            {
                "workflow_execution_id": row["workflow_execution_id"],
                "role": row["role"],
                "provider_name": row["provider_name"],
                "execution_mode": row["execution_mode"],
                "simulated": row["simulated"],
                "configured_model": row["configured_model"],
                "response_model": row["response_model"],
                "successful_live_execution": row["successful_live_execution"],
                "token_usage_status": row["token_usage_status"],
                "prompt_tokens": row["prompt_tokens"],
                "output_tokens": row["output_tokens"],
                "total_tokens": row["total_tokens"],
                "content_sha256": row["content_sha256"],
                "extraction_outcome": row["extraction_outcome"],
            }
            for row in connection.execute(
                "SELECT workflow_execution_id, role, provider_name, execution_mode, "
                "simulated, configured_model, response_model, successful_live_execution, "
                "token_usage_status, prompt_tokens, output_tokens, total_tokens, "
                "content_sha256, extraction_outcome "
                "FROM extraction_provenance ORDER BY workflow_execution_id, role"
            )
        ]
        events = [
            {
                "workflow_execution_id": row["workflow_execution_id"],
                "sequence": row["sequence"],
                "stage": row["stage"],
                "subject": row["subject"],
                "outcome": row["outcome"],
                "elapsed_ms": row["elapsed_ms"],
            }
            for row in connection.execute(
                "SELECT workflow_execution_id, sequence, stage, subject, outcome, elapsed_ms "
                "FROM workflow_events ORDER BY workflow_execution_id, sequence"
            )
        ]
        stored_results = []
        for row in connection.execute(
            "SELECT workflow_execution_id, result_json FROM workflow_executions ORDER BY rowid"
        ):
            payload = json.loads(row["result_json"])
            report = (
                payload.get("business_report") if isinstance(payload, dict) else None
            )
            stored_results.append(
                {
                    "workflow_execution_id": row["workflow_execution_id"],
                    "routing_outcome": None
                    if not isinstance(payload, dict)
                    else payload.get("routing_outcome"),
                    "reason_codes": None
                    if not isinstance(payload, dict)
                    else payload.get("reason_codes"),
                    "contract_extracted_values": None
                    if not isinstance(report, dict)
                    else report.get("contract_extracted_values"),
                    "invoice_extracted_values": None
                    if not isinstance(report, dict)
                    else report.get("invoice_extracted_values"),
                    "stage_results": None
                    if not isinstance(payload, dict)
                    else payload.get("stage_results"),
                }
            )
        review_items = [
            {
                "review_item_id": row["review_item_id"],
                "workflow_execution_id": row["workflow_execution_id"],
                "routing_outcome": row["routing_outcome"],
                "financial_approval": row["financial_approval"],
                "payment_action": row["payment_action"],
            }
            for row in connection.execute(
                "SELECT review_item_id, workflow_execution_id, routing_outcome, "
                "financial_approval, payment_action FROM review_items ORDER BY rowid"
            )
        ]
        review_states = [
            {"review_item_id": row["review_item_id"], "state": row["state"]}
            for row in connection.execute(
                "SELECT review_item_id, state FROM review_states ORDER BY review_item_id"
            )
        ]
        return {
            "integrity_check": integrity,
            "foreign_key_check": foreign_keys,
            "counts": counts,
            "invoices": invoices,
            "workflows": workflows,
            "provenance": provenance,
            "review_states": review_states,
            "review_items": review_items,
            "events": events,
            "stored_results": stored_results,
        }
    finally:
        connection.close()


def _count(connection: sqlite3.Connection, table: str) -> int:
    allowed = {
        "invoice_records",
        "deduplication_executions",
        "workflow_executions",
        "workflow_events",
        "review_items",
        "review_states",
        "extraction_provenance",
    }
    if table not in allowed:
        raise HarnessError("refusing to count an unexpected table")
    return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _rule_map(detail: dict[str, Any]) -> dict[str, dict[str, Any]]:
    report = detail.get("business_report") or {}
    rules = report.get("rule_results") or []
    mapped: dict[str, dict[str, Any]] = {}
    for rule in rules:
        if isinstance(rule, dict) and "rule_id" in rule:
            mapped[str(rule["rule_id"])] = rule
    return mapped


def _stage_statuses(detail: dict[str, Any]) -> list[dict[str, Any]]:
    stages = detail.get("stage_results") or []
    observed: list[dict[str, Any]] = []
    for stage in stages:
        if isinstance(stage, dict):
            observed.append(
                {
                    "stage": stage.get("stage"),
                    "subject": stage.get("subject"),
                    "status": stage.get("status"),
                    "reason_codes": stage.get("reason_codes"),
                }
            )
    return observed


def _extraction_durations(detail: dict[str, Any]) -> list[dict[str, Any]]:
    events = detail.get("events") or []
    observed: list[dict[str, Any]] = []
    for event in events:
        if isinstance(event, dict) and event.get("stage") == "EXTRACTION":
            observed.append(
                {
                    "subject": event.get("subject"),
                    "elapsed_ms": event.get("elapsed_ms"),
                    "outcome": event.get("outcome"),
                }
            )
    return observed


def run_live_experiment(evidence_path: Path | None) -> dict[str, Any]:
    require_live_configuration()
    expectations = load_expectations()
    if file_sha256(CONTRACT) != expectations["contract"]["content_sha256"]:
        raise HarnessError(
            "contract fixture hash does not match the independent expectation"
        )
    if file_sha256(MATCHING) != expectations["experiment_a"]["content_sha256"]:
        raise HarnessError(
            "matching invoice hash does not match the independent expectation"
        )
    if file_sha256(OVERBILLED) != expectations["experiment_b"]["content_sha256"]:
        raise HarnessError(
            "overbilling invoice hash does not match the independent expectation"
        )

    owner_health_before = _http_json("http://127.0.0.1:8000/health")
    metadata = lookup_model_metadata(LIVE_MODEL)

    if ISOLATED_ROOT.exists():
        cleanup_isolated_root(ISOLATED_ROOT)
    ISOLATED_ROOT.mkdir(parents=True, exist_ok=True)
    database = ISOLATED_ROOT / "awre-live.db"
    counter_path = ISOLATED_ROOT / "generation-attempts.txt"
    config = stack.StackConfig(
        awre_port=AWRE_PORT,
        n8n_port=N8N_PORT,
        awre_database=database,
        state_root=ISOLATED_ROOT / "n8n-state",
    )

    api_process: subprocess.Popen[bytes] | None = None
    n8n_started = False
    evidence: dict[str, Any] = {
        "label": "LIVE Gemini end-to-end validation; synthetic documents only",
        "model_metadata": metadata,
        "sdk_retry_attempts": 1,
        "maximum_generation_attempts": MAX_GENERATION_ATTEMPTS,
        "owner_health_before": owner_health_before,
        "database_decision": expectations["database_decision"],
        "expectations_file": "tests/fixtures/expected/live-end-to-end-expectations.json",
    }
    try:
        if (
            stack.port_in_use(AWRE_PORT)
            or stack.port_in_use(N8N_PORT)
            or stack.port_in_use(N8N_PORT + 1)
        ):
            raise HarnessError("an isolated live port is already occupied")
        api_process = start_live_api(
            database=database,
            counter_path=counter_path,
            port=AWRE_PORT,
            log_path=ISOLATED_ROOT / "logs" / "awre-live.log",
        )
        live_health = _http_json(f"http://127.0.0.1:{AWRE_PORT}/health")
        evidence["live_health"] = live_health
        stack.start_n8n(config)
        n8n_started = True

        evidence["experiment_a"] = _run_submission(
            config,
            counter_path,
            key=expectations["experiment_a"]["idempotency_key"],
            contract=CONTRACT,
            invoice=MATCHING,
        )
        remaining = MAX_GENERATION_ATTEMPTS - read_attempt_count(counter_path)
        if remaining >= 2:
            evidence["experiment_b"] = _run_submission(
                config,
                counter_path,
                key=expectations["experiment_b"]["idempotency_key"],
                contract=CONTRACT,
                invoice=OVERBILLED,
            )
        else:
            evidence["experiment_b"] = {
                "status": "NOT RUN",
                "reason": "fewer than two generation attempts remained",
            }

        counts_before_replay = audit_database(database)["counts"]
        evidence["replay"] = _run_replays(
            config,
            counter_path,
            expectations,
            evidence,
        )
        stop_process(api_process)
        api_process = None
        _wait_until(
            lambda: not stack.port_in_use(AWRE_PORT),
            "the isolated API port to be released",
            15,
        )
        api_process = start_offline_api(
            database=database,
            port=AWRE_PORT,
            log_path=ISOLATED_ROOT / "logs" / "awre-offline.log",
        )
        evidence["offline_restart"] = _replay_after_offline_restart(
            config, counter_path, expectations, evidence
        )
        evidence["counts_before_replay"] = counts_before_replay
        evidence["database_audit"] = audit_database(database)
        evidence["generation_attempts"] = read_attempt_count(counter_path)
        evidence["owner_health_after"] = _http_json("http://127.0.0.1:8000/health")
        assert_owner_state_preserved()
        return sanitize_evidence(evidence)
    except Exception as error:
        evidence["failure"] = type(error).__name__
        if isinstance(error, HarnessError):
            evidence["failure_message"] = str(error)
        raise
    finally:
        if n8n_started:
            try:
                stack.stop_n8n(config)
            except Exception as stop_error:
                evidence["n8n_stop_failure"] = type(stop_error).__name__
        stop_process(api_process)
        if database.is_file() and "database_audit" not in evidence:
            try:
                evidence["database_audit"] = audit_database(database)
            except Exception as audit_error:
                evidence["database_audit_failure"] = type(audit_error).__name__
        if counter_path.is_file():
            evidence["generation_attempts"] = read_attempt_count(counter_path)
        try:
            evidence["owner_health_after"] = _http_json("http://127.0.0.1:8000/health")
        except Exception:
            evidence["owner_health_after"] = "UNAVAILABLE"
        if evidence_path is not None:
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_path.write_text(
                json.dumps(sanitize_evidence(evidence), indent=2) + "\n",
                encoding="utf-8",
            )
        cleanup_isolated_root(ISOLATED_ROOT)


def _run_submission(
    config: stack.StackConfig,
    counter_path: Path,
    *,
    key: str,
    contract: Path,
    invoice: Path,
) -> dict[str, Any]:
    before = read_attempt_count(counter_path)
    status, body, elapsed_ms = submit_webhook(
        config.webhook_url, key=key, contract=contract, invoice=invoice
    )
    after = read_attempt_count(counter_path)
    if after > MAX_GENERATION_ATTEMPTS:
        raise HarnessError("generation budget was exceeded")
    record: dict[str, Any] = {
        "idempotency_key": key,
        "http_status": status,
        "end_to_end_latency_ms": round(elapsed_ms, 3),
        "generation_attempts_before": before,
        "generation_attempts_after": after,
        "generation_attempts_this_submission": after - before,
        "n8n_body": body,
    }
    execution_id = None
    if isinstance(body, dict):
        awre = body.get("awre")
        if isinstance(awre, dict):
            execution_id = awre.get("workflow_execution_id")
        execution_id = execution_id or body.get("workflow_execution_id")
    if isinstance(execution_id, str) and execution_id:
        detail = fetch_workflow(config.awre_port, execution_id)
        record["workflow_detail"] = {
            "outcome": detail.get("outcome"),
            "business_outcome": detail.get("business_outcome"),
            "deduplication_classification": detail.get("deduplication_classification"),
            "financial_approval": detail.get("financial_approval"),
            "payment_action": detail.get("payment_action"),
            "provider_mode": detail.get("provider_mode"),
            "simulated": detail.get("simulated"),
            "duration_ms": detail.get("duration_ms"),
            "contract": detail.get("contract"),
            "invoice": detail.get("invoice"),
            "review": detail.get("review"),
            "execution_provenance": detail.get("execution_provenance"),
            "extracted_contract": (detail.get("business_report") or {}).get(
                "contract_extracted_values"
            ),
            "extracted_invoice": (detail.get("business_report") or {}).get(
                "invoice_extracted_values"
            ),
            "rules": _rule_map(detail),
            "stages": _stage_statuses(detail),
            "extraction_durations": _extraction_durations(detail),
            "reason_codes": detail.get("reason_codes"),
            "events": [
                {
                    "sequence": event.get("sequence"),
                    "stage": event.get("stage"),
                    "subject": event.get("subject"),
                    "outcome": event.get("outcome"),
                    "elapsed_ms": event.get("elapsed_ms"),
                }
                for event in (detail.get("events") or [])
                if isinstance(event, dict)
            ],
            "event_count": len(detail.get("events") or []),
        }
        review = detail.get("review")
        if isinstance(review, dict) and isinstance(review.get("review_item_id"), str):
            record["review_item"] = _http_json(
                f"http://127.0.0.1:{config.awre_port}/api/v1/reviews/{review['review_item_id']}"
            )
    return record


def _run_replays(
    config: stack.StackConfig,
    counter_path: Path,
    expectations: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    experiment_a = evidence.get("experiment_a") or {}
    detail = experiment_a.get("workflow_detail")
    if not isinstance(detail, dict):
        return {
            "status": "NOT RUN",
            "reason": "experiment A did not store a terminal result",
        }
    key = expectations["experiment_a"]["idempotency_key"]
    before = read_attempt_count(counter_path)
    status, body, elapsed_ms = submit_webhook(
        config.webhook_url, key=key, contract=CONTRACT, invoice=MATCHING
    )
    after = read_attempt_count(counter_path)
    results["identical_replay"] = {
        "http_status": status,
        "body": body,
        "latency_ms": round(elapsed_ms, 3),
        "generation_attempts_before": before,
        "generation_attempts_after": after,
    }
    before = read_attempt_count(counter_path)
    conflict_status, conflict_body, conflict_ms = submit_webhook(
        config.webhook_url, key=key, contract=CONTRACT, invoice=OVERBILLED
    )
    after = read_attempt_count(counter_path)
    results["conflicting_replay"] = {
        "http_status": conflict_status,
        "body": conflict_body,
        "latency_ms": round(conflict_ms, 3),
        "generation_attempts_before": before,
        "generation_attempts_after": after,
    }
    return results


def _replay_after_offline_restart(
    config: stack.StackConfig,
    counter_path: Path,
    expectations: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    experiment_a = evidence.get("experiment_a") or {}
    if not isinstance(experiment_a.get("workflow_detail"), dict):
        return {
            "status": "NOT RUN",
            "reason": "experiment A did not store a terminal result",
        }
    health = _http_json(f"http://127.0.0.1:{config.awre_port}/health")
    before = read_attempt_count(counter_path)
    status, body, elapsed_ms = submit_webhook(
        config.webhook_url,
        key=expectations["experiment_a"]["idempotency_key"],
        contract=CONTRACT,
        invoice=MATCHING,
    )
    after = read_attempt_count(counter_path)
    execution_id = None
    if isinstance(body, dict):
        awre = body.get("awre")
        if isinstance(awre, dict):
            execution_id = awre.get("original_workflow_execution_id") or awre.get(
                "workflow_execution_id"
            )
    detail = None
    if isinstance(execution_id, str) and execution_id:
        detail = fetch_workflow(config.awre_port, execution_id)
    return {
        "health": health,
        "http_status": status,
        "body": body,
        "latency_ms": round(elapsed_ms, 3),
        "generation_attempts_before": before,
        "generation_attempts_after": after,
        "stored_provenance": None
        if detail is None
        else detail.get("execution_provenance"),
        "current_provider_mode": None
        if detail is None
        else detail.get("provider_mode"),
        "current_simulated": None if detail is None else detail.get("simulated"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bounded live Gemini n8n end-to-end validation"
    )
    parser.add_argument("--live", action="store_true", help="Required opt-in")
    parser.add_argument("--evidence", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        require_live_opt_in(args.live)
        evidence = run_live_experiment(args.evidence)
    except HarnessError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {"generation_attempts": evidence.get("generation_attempts")}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

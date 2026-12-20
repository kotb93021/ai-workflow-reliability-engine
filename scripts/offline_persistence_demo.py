#!/usr/bin/env python3
"""Offline persistence demo (Day 003 Task 001).

Runs the real ingestion, extraction orchestration, semantic verification, business validation,
deduplication and workflow routing against a real SQLite database in a temporary directory.
Only the provider boundary is replaced by an offline scripted provider.

ALL EXTRACTION RESULTS SHOWN HERE ARE SIMULATED. They are not Gemini output, and no API key is
used or needed. No network connection is made. The database lives in a temporary directory and
is deleted before this script exits. Nothing is left behind.

Registering an invoice means "seen". It is never approval, and no payment is made. A
READY_FOR_HUMAN_REVIEW result is a recommendation for a person, not a decision.

Row counts printed below are read by a separate plain-SQL, read-only connection, not by the
persistence classes the demo exercises.

Usage:
    python scripts/offline_persistence_demo.py
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from awre.business import BusinessValidationService
from awre.deduplication import DeduplicationService
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.persistence import (
    AFTER_COMMIT,
    AFTER_REVIEW_ITEM,
    Database,
    FaultInjector,
    PersistentStores,
    open_stores,
)
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from awre.workflows import WorkflowResult, WorkflowService

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

CONTRACT = "valid-contract-001"
VALID = "matching-invoice-001"
OVERBILLED = "amount-discrepancy-invoice-001"
PENNY = "penny-overbilled-invoice-001"
UNDERBILLED = "underbilled-invoice-001"


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((EXPECTED_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _source(name: str) -> Path:
    return REPO_ROOT / _fixture(name)["source_path"]


class DemoProvider:
    """Offline scripted provider that counts its calls. Thread safe."""

    name = "mock-demo"
    mode = "mock"
    model = None

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()
        self._scripts: dict[DocumentKind, ScriptedMockProvider] = {}

    def script(self, contract: str, invoice: str) -> None:
        for kind, name in (
            (DocumentKind.CONTRACT, contract),
            (DocumentKind.INVOICE, invoice),
        ):
            payload = build_mock_payload(kind, _fixture(name)["fields"])
            self._scripts[kind] = ScriptedMockProvider(payload)

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        with self._lock:
            self.calls += 1
        return self._scripts[request.kind].generate(request)


def build_service(
    path: Path, provider: DemoProvider, faults: FaultInjector | None = None
) -> tuple[WorkflowService, PersistentStores]:
    """New connection, new stores, new services: everything a restarted process would build."""

    stores = (
        open_stores(path, faults=faults) if faults is not None else open_stores(path)
    )
    service = WorkflowService(
        FoundationPipeline(provider),
        BusinessValidationService(),
        DeduplicationService(stores.registry),
        stores.ledger,
        finalization=stores.boundary,
    )
    return service, stores


def row_counts(path: Path) -> tuple[int, int, int]:
    """(invoices, workflow executions, review items) from an independent read-only connection."""

    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return tuple(  # type: ignore[return-value]
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed names
            for table in ("invoice_records", "workflow_executions", "review_items")
        )
    finally:
        conn.close()


@dataclass(frozen=True)
class Row:
    step: str
    outcome: str
    idempotency: str
    retry: str
    counts: tuple[int, int, int]
    calls: int


def _describe(result: WorkflowResult) -> list[str]:
    lines = [
        f"  routing outcome:     {result.routing_outcome.value}",
        f"  idempotency outcome: {result.idempotency_outcome.value}",
        f"  reason codes:        {', '.join(result.reason_codes)}",
        f"  retry eligible:      {result.retry_eligible}",
        f"  review item id:      {result.review_item_id[:12] + '...' if result.review_item_id else 'none'}",
        f"  financial_approval={result.financial_approval} payment_action={result.payment_action}",
    ]
    return lines


# Expectations, written independently of the code that is run. (outcome, idempotency, retry,
# (invoices, workflow executions, review items) after the step, provider calls in the step.)
EXPECTED = {
    "1": ("READY_FOR_HUMAN_REVIEW", "FIRST_EXECUTION", "False", (1, 1, 1), 2),
    "2": ("RELOADED_EQUAL", "-", "-", (1, 1, 1), 0),
    "3": ("DUPLICATE_BLOCKED", "FIRST_EXECUTION", "False", (1, 2, 1), 2),
    "4": ("IDEMPOTENT_REPLAY", "REPLAYED", "False", (1, 2, 1), 0),
    "5": ("IDEMPOTENCY_CONFLICT", "KEY_CONFLICT", "False", (1, 2, 1), 0),
    "6": ("RETRYABLE_FAILURE", "NOT_RECORDED", "True", (1, 2, 1), 2),
    "7": ("BUSINESS_EXCEPTION", "FIRST_EXECUTION", "False", (2, 3, 2), 2),
    "8": ("RETRYABLE_FAILURE", "NOT_RECORDED", "True", (3, 4, 3), 2),
    "9": ("IDEMPOTENT_REPLAY", "REPLAYED", "False", (3, 4, 3), 0),
    "10": ("ONE_REGISTERED_THREE_BLOCKED", "-", "-", (4, 8, 4), 8),
}


def main() -> int:
    print("AWRE offline persistence demo")
    print(
        "All extraction results are SIMULATED by an offline scripted provider. They are not Gemini output."
    )
    print("No API key is used and no network connection is made.")
    print(
        "The SQLite database is in a temporary directory and is deleted before this script exits."
    )
    print(
        "Registering an invoice means 'seen', not approved. No payment is ever initiated."
    )
    print()

    workdir = Path(tempfile.mkdtemp(prefix="awre-persistence-demo-"))
    db_path = workdir / "awre-demo.db"
    rows: list[Row] = []
    provider = DemoProvider()
    ok = True

    def show(
        step: str,
        title: str,
        lines: list[str],
        outcome: str,
        idem: str,
        retry: str,
        calls: int,
    ) -> None:
        nonlocal ok
        counts = row_counts(db_path)
        expected = EXPECTED[step]
        matches = (outcome, idem, retry, counts, calls) == expected
        ok = ok and matches
        print("=" * 78)
        print(f"{step}. {title}")
        print("=" * 78)
        for line in lines:
            print(line)
        print(f"  PROVIDER CALLS:      {calls}")
        print(f"  ROWS (invoices, workflow results, review items): {counts}")
        print(f"  as expected:         {'yes' if matches else 'NO'}")
        print()
        rows.append(Row(step, outcome, idem, retry, counts, calls))

    def run(
        step: str,
        title: str,
        key: str,
        invoice: str,
        faults: FaultInjector | None = None,
        extra: str = "",
    ) -> WorkflowResult:
        provider.script(CONTRACT, invoice)
        before = provider.calls
        service, stores = build_service(db_path, provider, faults)
        try:
            result = service.run(_source(CONTRACT), _source(invoice), key)
        finally:
            stores.close()
        lines = [f"  idempotency key:     {key}", f"  invoice fixture:     {invoice}"]
        if extra:
            lines.append(f"  note:                {extra}")
        lines.extend(_describe(result))
        show(
            step,
            title,
            lines,
            result.routing_outcome.value,
            result.idempotency_outcome.value,
            str(result.retry_eligible),
            provider.calls - before,
        )
        return result

    try:
        first = run(
            "1",
            "Valid invoice into a brand-new database (schema created on first open)",
            "demo-1",
            VALID,
        )
        print(
            f"  (database schema version after first open: {Database(db_path).schema_version()})\n"
        )

        # 2. A restart: nothing in memory survives, only the file.
        _, stores = build_service(db_path, provider)
        try:
            entry = stores.ledger.get("demo-1")
        finally:
            stores.close()
        equal = entry is not None and entry.result == first
        show(
            "2",
            "Restart: close everything, reopen the file, reload the stored result",
            [f"  stored result equals the original result: {equal}"],
            "RELOADED_EQUAL" if equal else "RELOAD_DIFFERS",
            "-",
            "-",
            0,
        )

        run(
            "3",
            "Exact duplicate of step 1 under a new key, after the restart",
            "demo-3",
            VALID,
        )
        run(
            "4",
            "Idempotent replay of step 1 after the restart (no provider call)",
            "demo-1",
            VALID,
        )
        run(
            "5",
            "Idempotency conflict: the step 1 key with a different invoice",
            "demo-1",
            OVERBILLED,
        )

        faults = FaultInjector()
        faults.arm(AFTER_REVIEW_ITEM)
        run(
            "6",
            "Injected failure after the review item is written, before commit (rolled back)",
            "demo-6",
            OVERBILLED,
            faults,
            "the registration, result, events and review item were all rolled back",
        )
        run(
            "7",
            "Retry of step 6 with the same key (completes normally)",
            "demo-6",
            OVERBILLED,
        )

        faults = FaultInjector()
        faults.arm(AFTER_COMMIT)
        run(
            "8",
            "Injected failure after commit, before the caller gets the response (uncertain)",
            "demo-8",
            PENNY,
            faults,
            "the caller cannot know; the rows below show the commit actually happened",
        )
        run(
            "9",
            "Retry of step 8 with the same key (discovers the committed result)",
            "demo-8",
            PENNY,
        )

        # 10. Four threads, four connections, four different keys, one new invoice.
        provider.script(CONTRACT, UNDERBILLED)
        before = provider.calls

        def worker(index: int) -> WorkflowResult:
            service, stores = build_service(db_path, provider)
            try:
                return service.run(
                    _source(CONTRACT), _source(UNDERBILLED), f"demo-10-{index}"
                )
            finally:
                stores.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [
                future.result() for future in [pool.submit(worker, i) for i in range(4)]
            ]
        names = sorted(r.routing_outcome.value for r in results)
        registered = sum(
            1 for r in results if r.routing_outcome.value == "BUSINESS_EXCEPTION"
        )
        blocked = sum(
            1 for r in results if r.routing_outcome.value == "DUPLICATE_BLOCKED"
        )
        shape = (
            "ONE_REGISTERED_THREE_BLOCKED"
            if (registered, blocked) == (1, 3)
            else "UNEXPECTED"
        )
        show(
            "10",
            "Four concurrent submissions of the same new invoice under four keys",
            [f"  outcomes:            {', '.join(names)}"],
            shape,
            "-",
            "-",
            provider.calls - before,
        )

        print("=" * 78)
        print("Database checks (fresh connection, SQLite's own checks)")
        print("=" * 78)
        report = Database(db_path).check_integrity()
        print(f"  integrity_check:        {', '.join(report.integrity_check)}")
        print(f"  foreign_key_violations: {report.foreign_key_violations}")
        integrity_ok = report.clean
        ok = ok and integrity_ok
        print()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print("=" * 78)
    print("Summary")
    print("=" * 78)
    print(f"{'step':<5}{'outcome':<32}{'idempotency':<17}{'retry':<7}{'rows':<14}calls")
    for row in rows:
        print(
            f"{row.step:<5}{row.outcome:<32}{row.idempotency:<17}{row.retry:<7}{str(row.counts):<14}{row.calls}"
        )
    print()
    cleaned = not workdir.exists()
    print(f"Temporary database removed: {'yes' if cleaned else 'NO'}")
    ok = ok and cleaned
    print(
        "All steps matched the independently written expectations:",
        "yes" if ok else "NO",
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

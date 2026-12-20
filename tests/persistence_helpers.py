"""Helpers for persistence tests.

Real SQLite files in temporary directories. Only the provider boundary and the explicit
fault points are replaced. Expected values in tests come from literals and fixtures, and
database state is read through an independent read-only connection using plain SQL, never
through the persistence classes under test.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

from awre.business import BusinessValidationService, DocumentRole, EvidenceReference
from awre.deduplication import (
    DeduplicationReport,
    DeduplicationService,
    DuplicateClassification,
    IdempotencyOutcome,
)
from awre.deduplication.models import (
    BusinessIdentity,
    InvoiceRecord,
    StoredExecution,
    VerifiedInvoiceFacts,
)
from awre.persistence import NO_FAULTS, FaultInjector, PersistentStores, open_stores
from awre.pipeline.service import FoundationPipeline
from awre.workflows import WorkflowService
from tests.workflow_helpers import Harness, SwitchableProvider


def build_persistent_harness(
    path: Path,
    *,
    faults: FaultInjector = NO_FAULTS,
    provider: SwitchableProvider | None = None,
    busy_timeout_ms: int = 5000,
    atomic: bool = True,
    business: BusinessValidationService | None = None,
    dedup_policy: Any | None = None,
    workflow_policy: Any | None = None,
) -> tuple[Harness, PersistentStores]:
    """A full workflow service on a durable SQLite file. Close ``stores`` when done."""

    stores = open_stores(path, faults=faults, busy_timeout_ms=busy_timeout_ms)
    chosen_provider = SwitchableProvider() if provider is None else provider
    business = BusinessValidationService() if business is None else business
    dedup = (
        DeduplicationService(stores.registry)
        if dedup_policy is None
        else DeduplicationService(stores.registry, dedup_policy)
    )
    service = WorkflowService(
        FoundationPipeline(chosen_provider),
        business,
        dedup,
        stores.ledger,
        workflow_policy,
        finalization=stores.boundary if atomic else None,
    )
    harness = Harness(
        provider=chosen_provider,
        registry=stores.registry,  # type: ignore[arg-type]
        ledger=stores.ledger,
        service=service,
        business=business,
        dedup=dedup,
    )
    return harness, stores


@contextmanager
def raw_reader(path: Path) -> Iterator[sqlite3.Connection]:
    """An independent read-only connection for verifying real rows with plain SQL."""

    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def count(path: Path, table: str) -> int:
    with raw_reader(path) as conn:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])  # noqa: S608 - fixed names


def table_counts(path: Path) -> dict[str, int]:
    names = (
        "invoice_records",
        "deduplication_executions",
        "workflow_executions",
        "workflow_events",
        "review_items",
    )
    return {name: count(path, name) for name in names}


def query(path: Path, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    with raw_reader(path) as conn:
        return conn.execute(sql, params).fetchall()


def make_record(
    n: int = 1,
    *,
    vendor: str | None = None,
    invoice_id: str | None = None,
    amount: Decimal = Decimal("1250.00"),
    content_sha: str | None = None,
    quote: str = "Total: 1250.00 USD",
) -> InvoiceRecord:
    """A registered-invoice record built from literals (no pipeline)."""

    vendor_name = f"Vendor {n}" if vendor is None else vendor
    inv = f"INV-{n}" if invoice_id is None else invoice_id
    return InvoiceRecord(
        record_id=f"rec-{n}",
        content_sha256=f"{n:064x}" if content_sha is None else content_sha,
        document_id=f"doc-{n}",
        identity=BusinessIdentity.from_keys(f"vendor-key-{n}", f"invoice-key-{n}"),
        facts=VerifiedInvoiceFacts(
            vendor_name=vendor_name,
            invoice_id=inv,
            contract_reference="CTR-1001",
            currency="USD",
            total_amount=amount,
            invoice_date="2026-02-01",
        ),
        verification_run_id=f"verification-{n}",
        registered_by_execution_id=f"exec-{n}",
        registered_with_idempotency_key=f"key-{n}",
        evidence=(
            EvidenceReference(
                document_role=DocumentRole.INVOICE,
                document_id=f"doc-{n}",
                content_sha256=f"{n:064x}" if content_sha is None else content_sha,
                field_name="total_amount",
                verification_run_id=f"verification-{n}",
                verification_rule_id="VER-EXACT",
                verification_status="VERIFIED",
                original_extracted_value="1250.00",
                page_number=1,
                source_start_offset=7,
                source_end_offset=14,
                original_quote=quote,
            ),
        ),
    )


def make_execution(record: InvoiceRecord, key: str | None = None) -> StoredExecution:
    """A stored NEW_INVOICE dedup result for ``record``."""

    chosen_key = record.registered_with_idempotency_key if key is None else key
    report = DeduplicationReport(
        execution_id=record.registered_by_execution_id,
        policy_version="dedup-policy-v1",
        idempotency_key=chosen_key,
        request_fingerprint="a" * 64,
        idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
        classification=DuplicateClassification.NEW_INVOICE,
        reason_codes=("NEW_BUSINESS_IDENTITY",),
        explanation="No registered invoice has this business identity.",
        document_id=record.document_id,
        content_sha256=record.content_sha256,
        business_identity=record.identity,
        candidate_facts=record.facts,
        registered_record_id=record.record_id,
        verification_run_id=record.verification_run_id,
        evidence=record.evidence,
        registered=True,
        registry_size_after=1,
    )
    return StoredExecution(
        idempotency_key=chosen_key, request_fingerprint="a" * 64, report=report
    )


EMPTY_COUNTS = {
    "invoice_records": 0,
    "deduplication_executions": 0,
    "workflow_executions": 0,
    "workflow_events": 0,
    "review_items": 0,
}

# ----------------------------------------------------------------------------- schema version 1

V1_TABLES = (
    "invoice_records",
    "deduplication_executions",
    "workflow_executions",
    "workflow_events",
    "review_items",
)


def dump_v1_tables(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every version 1 table, read through an independent read-only connection."""

    with raw_reader(path) as conn:
        return {
            table: [
                tuple(row)
                for row in conn.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ).fetchall()
            ]  # noqa: S608
            for table in V1_TABLES
        }


def make_v1_database_with_cases(path: Path) -> list[str]:
    """A version 1 database holding real workflow results, written by the real workflow code.

    Only migration 1 is applied and the stores are assembled by hand, so migration 2 is not run.
    Returns the routing outcomes of the three runs.
    """

    from awre.persistence.database import Database
    from awre.persistence.ledger import SqliteWorkflowLedger
    from awre.persistence.migrations import MIGRATION_V1, apply_migrations
    from awre.persistence.registry import SqliteRegistry
    from awre.persistence.unit_of_work import SqliteFinalizationBoundary, SqliteSession
    from tests.workflow_helpers import CONFLICT_AMOUNT, OTHER_INVOICE

    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        assert apply_migrations(conn, (MIGRATION_V1,)) == 1
    finally:
        conn.close()
    session = SqliteSession(Database(path))
    registry = SqliteRegistry(session)
    ledger = SqliteWorkflowLedger(session)
    provider = SwitchableProvider()
    business = BusinessValidationService()
    dedup = DeduplicationService(registry)
    service = WorkflowService(
        FoundationPipeline(provider),
        business,
        dedup,
        ledger,
        None,
        finalization=SqliteFinalizationBoundary(session),
    )
    harness = Harness(
        provider=provider,
        registry=registry,  # type: ignore[arg-type]
        ledger=ledger,
        service=service,
        business=business,
        dedup=dedup,
    )
    try:
        results = [
            harness.run(key="v1-a"),
            harness.run(invoice=OTHER_INVOICE, key="v1-b"),
            harness.run(invoice=CONFLICT_AMOUNT, key="v1-c"),
        ]
    finally:
        session.close()
    return [result.routing_outcome.value for result in results]

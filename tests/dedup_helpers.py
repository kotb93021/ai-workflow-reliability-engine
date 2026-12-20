"""Helpers for deduplication tests.

Only the external provider boundary is replaced. Ingestion, extraction
orchestration, schema validation, semantic verification, and deduplication all
run for real. Expected values come from JSON fixtures that are separate from the
source documents and from the code under test.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from types import TracebackType
from typing import Any

from awre.deduplication import (
    DeduplicationReport,
    DeduplicationService,
    InMemoryRegistry,
    InvoiceRecord,
    RegistryError,
    RegistryTransaction,
    StoredExecution,
)
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.models import PipelineResult
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from tests.business_helpers import document_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]

MATCHING = "matching-invoice-001"
MATCHING_PDF = "matching-invoice-001-pdf"
REISSUED = "reissued-invoice-001"
CONFLICT_AMOUNT = "conflicting-amount-invoice-001"
CONFLICT_CURRENCY = "conflicting-currency-invoice-001"
CONFLICT_DATE = "conflicting-date-invoice-001"
CONFLICT_REFERENCE = "conflicting-contract-reference-invoice-001"
OTHER_VENDOR_SAME_ID = "same-id-other-vendor-invoice-001"
CASE_VARIANT_VENDOR = "case-variant-vendor-invoice-001"
COMMA_VENDOR = "comma-vendor-same-id-invoice-001"
MISSING_INVOICE_ID = "missing-invoice-id-invoice-001"
SAME_VENDOR_OTHER_ID = "amount-discrepancy-invoice-001"  # INV-2002 from the same vendor


def run_invoice(
    fixture_id: str,
    ai: dict[str, Any] | None = None,
    *,
    path: Path | None = None,
    provider: Any | None = None,
) -> PipelineResult:
    """Run the real pipeline on an invoice fixture. ``path`` substitutes the file read."""

    fixture = document_fixture(fixture_id)
    spec = {} if ai is None else ai
    chosen = (
        provider
        if provider is not None
        else ScriptedMockProvider(
            build_mock_payload(
                DocumentKind(fixture["kind"]),
                fixture["fields"],
                value_overrides=spec.get("value_overrides"),
                quote_overrides=spec.get("quote_overrides"),
            )
        )
    )
    source = REPO_ROOT / fixture["source_path"] if path is None else path
    return FoundationPipeline(chosen).run(source, kind=DocumentKind.INVOICE)


def source_bytes(fixture_id: str) -> bytes:
    return (REPO_ROOT / document_fixture(fixture_id)["source_path"]).read_bytes()


def independent_sha256(fixture_id: str) -> str:
    return hashlib.sha256(source_bytes(fixture_id)).hexdigest()


def independent_request_fingerprint(document_sha256: str) -> str:
    """Hand-built canonical form, written out independently of the implementation."""

    text = (
        '{"document_sha256":"%s","policy_version":"dedup-policy-v1",'
        '"schema":"awre-dedup-request-v1"}' % document_sha256
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_service() -> tuple[DeduplicationService, InMemoryRegistry]:
    registry = InMemoryRegistry()
    return DeduplicationService(registry), registry


def stored_record(
    registry: InMemoryRegistry, identity_digest: str
) -> InvoiceRecord | None:
    with registry.transaction() as tx:
        return tx.find_record_by_identity(identity_digest)


def record_for(
    report: DeduplicationReport, registry: InMemoryRegistry
) -> InvoiceRecord:
    assert report.business_identity is not None
    record = stored_record(registry, report.business_identity.digest)
    assert record is not None
    return record


# --- failure and latency injection around the real in-memory registry ---------------


class _ProxyTransaction(RegistryTransaction):
    def __init__(self, inner: RegistryTransaction, hook: Callable[[str], None]) -> None:
        self._inner = inner
        self._hook = hook

    def get_execution(self, idempotency_key: str) -> StoredExecution | None:
        self._hook("get_execution")
        return self._inner.get_execution(idempotency_key)

    def find_record_by_content_hash(self, content_sha256: str) -> InvoiceRecord | None:
        self._hook("find_record_by_content_hash")
        return self._inner.find_record_by_content_hash(content_sha256)

    def find_record_by_identity(self, identity_digest: str) -> InvoiceRecord | None:
        self._hook("find_record_by_identity")
        return self._inner.find_record_by_identity(identity_digest)

    def add_record(self, record: InvoiceRecord) -> None:
        self._hook("add_record")
        self._inner.add_record(record)

    def store_execution(self, execution: StoredExecution) -> None:
        self._hook("store_execution")
        self._inner.store_execution(execution)

    def record_count(self) -> int:
        self._hook("record_count")
        return self._inner.record_count()


class _ProxyContext(AbstractContextManager[RegistryTransaction]):
    def __init__(
        self,
        inner: AbstractContextManager[RegistryTransaction],
        hook: Callable[[str], None],
    ) -> None:
        self._inner = inner
        self._hook = hook

    def __enter__(self) -> RegistryTransaction:
        self._hook("begin")
        return _ProxyTransaction(self._inner.__enter__(), self._hook)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc_type is None:
            try:
                self._hook("commit")
            except RegistryError as error:
                self._inner.__exit__(type(error), error, error.__traceback__)
                raise
        self._inner.__exit__(exc_type, exc, traceback)


class HookedRegistry(InMemoryRegistry):
    """The real in-memory registry with a hook called before every operation.

    The hook may raise ``RegistryError`` (failure injection), raise anything else,
    sleep (latency injection that widens race windows), or record calls.
    """

    def __init__(self, hook: Callable[[str], None] | None = None) -> None:
        super().__init__()
        self.hook: Callable[[str], None] = (
            (lambda operation: None) if hook is None else hook
        )

    def transaction(self) -> AbstractContextManager[RegistryTransaction]:
        return _ProxyContext(
            super().transaction(), lambda operation: self.hook(operation)
        )


def failing_on(operation: str, error: Exception | None = None) -> Callable[[str], None]:
    raised = RegistryError("injected registry failure") if error is None else error

    def hook(name: str) -> None:
        if name == operation:
            raise raised

    return hook


def report_signature(report: DeduplicationReport) -> tuple[Any, ...]:
    """Fields that must not depend on the provider."""

    return (
        report.classification,
        report.idempotency_outcome,
        report.reason_codes,
        None if report.business_identity is None else report.business_identity.digest,
        report.candidate_facts,
        report.content_sha256,
        tuple(
            (item.field_name, item.existing_value, item.candidate_value)
            for item in report.conflicts
        ),
    )


def dump(report: DeduplicationReport) -> str:
    return json.dumps(report.model_dump(mode="json"), sort_keys=True)

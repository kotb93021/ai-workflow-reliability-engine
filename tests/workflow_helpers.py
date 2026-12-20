"""Helpers for workflow tests.

Only the provider boundary and explicitly injected fault boundaries are replaced.
Ingestion, extraction orchestration, semantic verification, business validation,
deduplication, and workflow routing all run for real. Expected values come from
JSON fixtures and from literals in the tests, never from the workflow code.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from awre.business import BusinessValidationService
from awre.deduplication import DeduplicationService, InMemoryRegistry
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from awre.workflows import (
    InMemoryWorkflowLedger,
    WorkflowLedger,
    WorkflowPolicy,
    WorkflowResult,
    WorkflowService,
)
from awre.workflows.ledger import CommitOutcome, LedgerEntry, LedgerError
from awre.workflows.models import ReviewItem
from tests.business_helpers import document_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]

CONTRACT = "valid-contract-001"
UNVERIFIED_CONTRACT = "unverified-contract-001"
MATCHING = "matching-invoice-001"
MATCHING_PDF = "matching-invoice-001-pdf"
REISSUED = "reissued-invoice-001"
CONFLICT_AMOUNT = "conflicting-amount-invoice-001"
OVERBILLED = "penny-overbilled-invoice-001"
UNDERBILLED = "underbilled-invoice-001"
CURRENCY_MISMATCH = "currency-mismatch-invoice-001"
VENDOR_MISMATCH = "vendor-mismatch-invoice-001"
REFERENCE_MISMATCH = "contract-reference-mismatch-invoice-001"
MISSING_REQUIRED = "missing-required-invoice-001"
OTHER_INVOICE = (
    "amount-discrepancy-invoice-001"  # INV-2002, genuine overbilling of 150.00
)

KEYS = {DocumentKind.CONTRACT: "contract", DocumentKind.INVOICE: "invoice"}


def source_path(fixture_id: str) -> Path:
    return REPO_ROOT / document_fixture(fixture_id)["source_path"]


class SwitchableProvider:
    """Offline provider whose scripted answer can be chosen per document kind before each run.

    It counts every call, so tests can observe whether a provider was called at all.
    """

    name = "mock-switchable"
    mode = "mock"
    model = None

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._scripts: dict[DocumentKind, ScriptedMockProvider] = {}
        self._errors: dict[DocumentKind, Exception] = {}
        self._raw: dict[DocumentKind, str | None] = {}
        self._before_call: Callable[[DocumentKind], None] | None = None
        self.calls: list[DocumentKind] = []

    @property
    def call_count(self) -> int:
        with self._lock:
            return len(self.calls)

    def use(
        self, kind: DocumentKind, fixture_id: str, ai: dict[str, Any] | None = None
    ) -> None:
        fixture = document_fixture(fixture_id)
        spec = {} if ai is None else ai
        payload = build_mock_payload(
            kind,
            fixture["fields"],
            value_overrides=spec.get("value_overrides"),
            quote_overrides=spec.get("quote_overrides"),
        )
        self._scripts[kind] = ScriptedMockProvider(payload)
        self._errors.pop(kind, None)
        self._raw.pop(kind, None)

    def fail(self, kind: DocumentKind, error: Exception) -> None:
        self._errors[kind] = error

    def clear_errors(self) -> None:
        self._errors.clear()

    def raw(self, kind: DocumentKind, text: str | None) -> None:
        self._raw[kind] = text

    def before_call(self, hook: Callable[[DocumentKind], None] | None) -> None:
        self._before_call = hook

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        with self._lock:
            self.calls.append(request.kind)
        if self._before_call is not None:
            self._before_call(request.kind)
        if request.kind in self._errors:
            raise self._errors[request.kind]
        if request.kind in self._raw:
            return ProviderResponse(
                raw_text=self._raw[request.kind],
                provider_name=self.name,
                model=None,
                mode=self.mode,
                mock_generated=True,
            )
        return self._scripts[request.kind].generate(request)


class FaultyLedger(WorkflowLedger):
    """The real in-memory ledger with injectable failures."""

    def __init__(self) -> None:
        self.inner = InMemoryWorkflowLedger()
        self.fail_get = False
        self.fail_commit = False
        self.commit_attempts = 0

    def get(self, idempotency_key: str) -> LedgerEntry | None:
        if self.fail_get:
            raise LedgerError("injected ledger read failure")
        return self.inner.get(idempotency_key)

    def commit(
        self, entry: LedgerEntry, review_item: ReviewItem | None
    ) -> CommitOutcome:
        self.commit_attempts += 1
        if self.fail_commit:
            raise LedgerError("injected ledger write failure")
        return self.inner.commit(entry, review_item)

    def review_item_count(self) -> int:
        return self.inner.review_item_count()

    def review_items(self) -> tuple[ReviewItem, ...]:
        return self.inner.review_items()

    def entry_count(self) -> int:
        return self.inner.entry_count()


@dataclass
class Harness:
    provider: SwitchableProvider
    registry: InMemoryRegistry
    ledger: WorkflowLedger
    service: WorkflowService
    business: BusinessValidationService
    dedup: DeduplicationService
    errors: dict[str, Exception] = field(default_factory=dict)

    def run(
        self,
        contract: str = CONTRACT,
        invoice: str = MATCHING,
        key: str = "wf-key-1",
        *,
        contract_ai: dict[str, Any] | None = None,
        invoice_ai: dict[str, Any] | None = None,
        contract_path: Path | None = None,
        invoice_path: Path | None = None,
        contract_error: Exception | None = None,
        invoice_error: Exception | None = None,
        contract_raw: str | None = None,
        invoice_raw: str | None = None,
    ) -> WorkflowResult:
        self.provider.use(DocumentKind.CONTRACT, contract, contract_ai)
        self.provider.use(DocumentKind.INVOICE, invoice, invoice_ai)
        for kind, error, raw in (
            (DocumentKind.CONTRACT, contract_error, contract_raw),
            (DocumentKind.INVOICE, invoice_error, invoice_raw),
        ):
            if error is not None:
                self.provider.fail(kind, error)
            if raw is not None:
                self.provider.raw(kind, raw)
        return self.service.run(
            source_path(contract) if contract_path is None else contract_path,
            source_path(invoice) if invoice_path is None else invoice_path,
            key,
        )

    def registry_size(self) -> int:
        return self.registry.record_count()


def build_harness(
    *,
    registry: InMemoryRegistry | None = None,
    ledger: WorkflowLedger | None = None,
    business: BusinessValidationService | None = None,
    dedup: Any | None = None,
    policy: WorkflowPolicy | None = None,
    pipeline: Any | None = None,
    provider: SwitchableProvider | None = None,
) -> Harness:
    chosen_provider = SwitchableProvider() if provider is None else provider
    chosen_registry = InMemoryRegistry() if registry is None else registry
    chosen_ledger = InMemoryWorkflowLedger() if ledger is None else ledger
    chosen_business = BusinessValidationService() if business is None else business
    chosen_dedup = DeduplicationService(chosen_registry) if dedup is None else dedup
    service = WorkflowService(
        FoundationPipeline(chosen_provider) if pipeline is None else pipeline,
        chosen_business,
        chosen_dedup,
        chosen_ledger,
        policy,
    )
    return Harness(
        provider=chosen_provider,
        registry=chosen_registry,
        ledger=chosen_ledger,
        service=service,
        business=chosen_business,
        dedup=chosen_dedup,
    )


def stage_status(result: WorkflowResult, stage: str, subject: str | None = None) -> str:
    for item in result.stage_results:
        if (
            item.stage.value == stage
            and (None if item.subject is None else item.subject.value) == subject
        ):
            return item.status.value
    raise AssertionError(f"no stage result for {stage}/{subject}")

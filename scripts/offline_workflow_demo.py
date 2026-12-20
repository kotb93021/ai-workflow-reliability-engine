#!/usr/bin/env python3
"""Offline end-to-end workflow demo (Day 002 Task 003).

Runs the real ingestion, extraction orchestration, semantic verification, business
validation, deduplication, and workflow routing on synthetic documents. Only the
provider boundary is replaced by an offline scripted provider.

ALL EXTRACTION RESULTS SHOWN HERE ARE SIMULATED. They are not Gemini output, and no
API key is used or needed. The registry and the workflow ledger are in memory only:
nothing persists after this process exits.
Registering an invoice means "seen". It is never approval, and no payment is made.
A READY_FOR_HUMAN_REVIEW result is a recommendation for a person, not a decision.

Usage:
    python scripts/offline_workflow_demo.py
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from awre.business import BusinessValidationService
from awre.deduplication import DeduplicationService, InMemoryRegistry
from awre.extraction.errors import TimeoutError_
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from awre.workflows import (
    ExceptionCategory,
    InMemoryWorkflowLedger,
    RoutingOutcome,
    WorkflowIdempotencyOutcome,
    WorkflowResult,
    WorkflowService,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

R = RoutingOutcome
W = WorkflowIdempotencyOutcome

CONTRACT = "valid-contract-001"
UNVERIFIED_CONTRACT = "unverified-contract-001"


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((EXPECTED_DIR / f"{name}.json").read_text(encoding="utf-8"))


class DemoProvider:
    """Offline scripted provider that counts calls and can raise a chosen error."""

    name = "mock-demo"
    mode = "mock"
    model = None

    def __init__(self) -> None:
        self.calls = 0
        self._scripts: dict[DocumentKind, ScriptedMockProvider] = {}
        self._errors: dict[DocumentKind, Exception] = {}

    def script(
        self,
        kind: DocumentKind,
        fixture_name: str,
        value_overrides: dict[str, str] | None,
    ) -> None:
        payload = build_mock_payload(
            kind, _fixture(fixture_name)["fields"], value_overrides=value_overrides
        )
        self._scripts[kind] = ScriptedMockProvider(payload)
        self._errors.pop(kind, None)

    def fail(self, kind: DocumentKind, error: Exception) -> None:
        self._errors[kind] = error

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        if request.kind in self._errors:
            raise self._errors[request.kind]
        return self._scripts[request.kind].generate(request)


@dataclass(frozen=True)
class Step:
    title: str
    contract: str
    invoice: str
    key: str
    # Expectations, written independently of the code that is run:
    outcome: RoutingOutcome
    idempotency: WorkflowIdempotencyOutcome
    retry_eligible: bool
    exception_category: ExceptionCategory | None
    registry_size: int
    review_items: int
    provider_calls: int
    invoice_overrides: dict[str, str] | None = None
    timeout_on_invoice: bool = False
    reason_codes_include: tuple[str, ...] = field(default_factory=tuple)


STEPS = (
    Step(
        "1. Valid new invoice",
        CONTRACT,
        "matching-invoice-001",
        "demo-1",
        R.READY_FOR_HUMAN_REVIEW,
        W.FIRST_EXECUTION,
        False,
        None,
        1,
        1,
        2,
    ),
    Step(
        "2. Incorrect AI extraction (simulated invoice total 9999.00)",
        CONTRACT,
        "matching-invoice-001",
        "demo-2",
        R.SOURCE_VERIFICATION_REQUIRED,
        W.FIRST_EXECUTION,
        False,
        ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION,
        1,
        2,
        2,
        invoice_overrides={"total_amount": "9999.00"},
    ),
    Step(
        "3. Genuine business discrepancy (invoice overbills the contract)",
        CONTRACT,
        "amount-discrepancy-invoice-001",
        "demo-3",
        R.BUSINESS_EXCEPTION,
        W.FIRST_EXECUTION,
        False,
        ExceptionCategory.BUSINESS_RULE_VIOLATION,
        2,
        3,
        2,
    ),
    Step(
        "4. Exact duplicate of step 1 under a new key",
        CONTRACT,
        "matching-invoice-001",
        "demo-4",
        R.DUPLICATE_BLOCKED,
        W.FIRST_EXECUTION,
        False,
        ExceptionCategory.DUPLICATE_INVOICE,
        2,
        3,
        2,
    ),
    Step(
        "5. Business duplicate (reissued document, same invoice identity)",
        CONTRACT,
        "reissued-invoice-001",
        "demo-5",
        R.DUPLICATE_BLOCKED,
        W.FIRST_EXECUTION,
        False,
        ExceptionCategory.DUPLICATE_INVOICE,
        2,
        3,
        2,
    ),
    Step(
        "6. Conflicting duplicate (same identity, different amount)",
        CONTRACT,
        "conflicting-amount-invoice-001",
        "demo-6",
        R.DUPLICATE_CONFLICT,
        W.FIRST_EXECUTION,
        False,
        ExceptionCategory.CONFLICTING_DUPLICATE,
        2,
        4,
        2,
    ),
    Step(
        "7. Provider timeout on the invoice (simulated)",
        CONTRACT,
        "matching-invoice-001",
        "demo-7",
        R.RETRYABLE_FAILURE,
        W.NOT_RECORDED,
        True,
        ExceptionCategory.PROVIDER_TIMEOUT,
        2,
        4,
        2,
        timeout_on_invoice=True,
    ),
    Step(
        "8. Idempotent replay of step 1 (same key, same request)",
        CONTRACT,
        "matching-invoice-001",
        "demo-1",
        R.IDEMPOTENT_REPLAY,
        W.REPLAYED,
        False,
        None,
        2,
        4,
        0,
    ),
    Step(
        "9. Idempotency conflict (step 1 key, different invoice)",
        CONTRACT,
        "amount-discrepancy-invoice-001",
        "demo-1",
        R.IDEMPOTENCY_CONFLICT,
        W.KEY_CONFLICT,
        False,
        ExceptionCategory.IDEMPOTENCY_CONFLICT,
        2,
        4,
        0,
    ),
    Step(
        "10. Changed contract under the step 1 key",
        UNVERIFIED_CONTRACT,
        "matching-invoice-001",
        "demo-1",
        R.IDEMPOTENCY_CONFLICT,
        W.KEY_CONFLICT,
        False,
        ExceptionCategory.IDEMPOTENCY_CONFLICT,
        2,
        4,
        0,
    ),
)


def _source(fixture_name: str) -> Path:
    return REPO_ROOT / _fixture(fixture_name)["source_path"]


def _describe(result: WorkflowResult) -> list[str]:
    lines = [
        f"  routing outcome:     {result.routing_outcome.value}",
        f"  idempotency outcome: {result.idempotency_outcome.value}",
        f"  reason codes:        {', '.join(result.reason_codes)}",
        f"  retry eligible:      {result.retry_eligible}   requires intervention: {result.requires_intervention}",
    ]
    if result.exception is not None:
        lines.append(
            f"  exception category:  {result.exception.category.value} "
            f"(stage {result.exception.source_stage.value}, code {result.exception.reason_code})"
        )
    lines.append("  stages:")
    for item in result.stage_results:
        subject = "-" if item.subject is None else item.subject.value
        lines.append(f"    {item.stage.value:<22}{subject:<10}{item.status.value}")
    if result.original_workflow_execution_id is not None:
        lines.append(
            f"  replay reference:    original execution {result.original_workflow_execution_id[:12]}..."
        )
    lines.append(f"  final state:         {result.final_state.value}")
    lines.append(
        f"  events recorded:     {len(result.events)}   duration: {result.duration_ms} ms"
    )
    lines.append(
        f"  review item id:     {result.review_item_id[:12] + '...' if result.review_item_id else 'none'}"
    )
    lines.append(
        f"  financial_approval={result.financial_approval} payment_action={result.payment_action}"
    )
    return lines


def main() -> int:
    print("AWRE offline workflow orchestration demo")
    print(
        "All extraction results are SIMULATED by an offline scripted provider. They are not Gemini output."
    )
    print(
        "No API key is used. The registry and ledger are in memory only and are discarded on exit."
    )
    print(
        "Registering an invoice means 'seen', not approved. No payment is ever initiated."
    )
    print()

    provider = DemoProvider()
    registry = InMemoryRegistry()
    ledger = InMemoryWorkflowLedger()
    service = WorkflowService(
        FoundationPipeline(provider),
        BusinessValidationService(),
        DeduplicationService(registry),
        ledger,
    )

    executions: dict[str, str] = {}
    summary: list[tuple[str, str, str, bool, int, int, int]] = []
    all_as_expected = True

    for step in STEPS:
        provider.script(DocumentKind.CONTRACT, step.contract, None)
        provider.script(DocumentKind.INVOICE, step.invoice, step.invoice_overrides)
        if step.timeout_on_invoice:
            provider.fail(
                DocumentKind.INVOICE, TimeoutError_("simulated provider timeout")
            )
        calls_before = provider.calls

        result = service.run(_source(step.contract), _source(step.invoice), step.key)

        calls = provider.calls - calls_before
        size = registry.record_count()
        reviews = ledger.review_item_count()
        executions.setdefault(step.key, result.workflow_execution_id)

        print("=" * 78)
        print(step.title)
        print("=" * 78)
        print(f"  idempotency key:     {step.key}")
        print(f"  simulated provider:  {provider.name} (mode={provider.mode})")
        for line in _describe(result):
            print(line)
        print(f"  PROVIDER CALLS:      {calls}")
        print(f"  REGISTRY SIZE AFTER: {size}")
        print(f"  REVIEW ITEMS AFTER:  {reviews}")

        category = None if result.exception is None else result.exception.category
        replay_ok = True
        if step.outcome is R.IDEMPOTENT_REPLAY:
            replay_ok = result.original_workflow_execution_id == executions[step.key]
        matches = (
            result.routing_outcome is step.outcome
            and result.idempotency_outcome is step.idempotency
            and result.retry_eligible is step.retry_eligible
            and category is step.exception_category
            and size == step.registry_size
            and reviews == step.review_items
            and calls == step.provider_calls
            and all(code in result.reason_codes for code in step.reason_codes_include)
            and replay_ok
            and result.financial_approval is False
            and result.payment_action is False
        )
        all_as_expected = all_as_expected and matches
        print(f"  as expected:         {'yes' if matches else 'NO'}")
        print()
        summary.append(
            (
                step.title.split(".")[0],
                result.routing_outcome.value,
                result.idempotency_outcome.value,
                result.retry_eligible,
                size,
                reviews,
                calls,
            )
        )

    print("=" * 78)
    print("Summary")
    print("=" * 78)
    print(
        f"{'step':<5}{'routing outcome':<30}{'idempotency':<18}{'retry':<7}{'registry':<10}{'reviews':<9}calls"
    )
    for number, outcome, idempotency, retry, size, reviews, calls in summary:
        print(
            f"{number:<5}{outcome:<30}{idempotency:<18}{str(retry):<7}{size:<10}{reviews:<9}{calls}"
        )
    print()
    print(
        "All steps matched the independently written expectations:",
        "yes" if all_as_expected else "NO",
    )
    return 0 if all_as_expected else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Offline deduplication and idempotency demo (Day 002 Task 002).

Runs the real ingestion, extraction orchestration, semantic verification, and
deduplication on synthetic invoices. Only the provider boundary is replaced by an
offline scripted provider.

ALL EXTRACTION RESULTS SHOWN HERE ARE SIMULATED. They are not Gemini output.
The registry is in memory only: nothing persists after this process exits.
Registering an invoice means "seen". It is never approval, and no payment is made.

Usage:
    python scripts/offline_deduplication_demo.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from awre.deduplication import (
    DeduplicationReport,
    DeduplicationService,
    DuplicateClassification,
    IdempotencyOutcome,
    InMemoryRegistry,
)
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

C = DuplicateClassification
I = IdempotencyOutcome  # noqa: E741


@dataclass(frozen=True)
class Step:
    title: str
    fixture: str
    key: str
    rename_to: str | None
    # Expected, written independently of the code that is run:
    expect_classification: DuplicateClassification
    expect_idempotency: IdempotencyOutcome
    expect_registry_size: int


STEPS = (
    Step(
        "1. First invoice submission",
        "matching-invoice-001",
        "demo-key-001",
        None,
        C.NEW_INVOICE,
        I.FIRST_EXECUTION,
        1,
    ),
    Step(
        "2. Identical file replay (new key)",
        "matching-invoice-001",
        "demo-key-002",
        None,
        C.EXACT_FILE_DUPLICATE,
        I.FIRST_EXECUTION,
        1,
    ),
    Step(
        "3. Renamed duplicate (same bytes, new filename)",
        "matching-invoice-001",
        "demo-key-003",
        "scanned-copy-final.txt",
        C.EXACT_FILE_DUPLICATE,
        I.FIRST_EXECUTION,
        1,
    ),
    Step(
        "4. Same invoice exported as PDF (different bytes)",
        "matching-invoice-001-pdf",
        "demo-key-004",
        None,
        C.BUSINESS_DUPLICATE,
        I.FIRST_EXECUTION,
        1,
    ),
    Step(
        "5. Conflicting duplicate (same identity, different amount)",
        "conflicting-amount-invoice-001",
        "demo-key-005",
        None,
        C.CONFLICTING_DUPLICATE,
        I.FIRST_EXECUTION,
        1,
    ),
    Step(
        "6. Safe idempotent replay (same key, same request)",
        "matching-invoice-001",
        "demo-key-001",
        None,
        C.NEW_INVOICE,
        I.REPLAYED,
        1,
    ),
    Step(
        "7. Idempotency key conflict (same key, different request)",
        "conflicting-amount-invoice-001",
        "demo-key-001",
        None,
        C.IDEMPOTENCY_CONFLICT,
        I.KEY_CONFLICT,
        1,
    ),
    Step(
        "8. A different invoice from the same vendor",
        "amount-discrepancy-invoice-001",
        "demo-key-008",
        None,
        C.NEW_INVOICE,
        I.FIRST_EXECUTION,
        2,
    ),
)


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((EXPECTED_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _run_pipeline(fixture: dict[str, Any], path: Path):
    payload = build_mock_payload(DocumentKind.INVOICE, fixture["fields"])
    return FoundationPipeline(ScriptedMockProvider(payload)).run(
        path, kind=DocumentKind.INVOICE
    )


def _describe(report: DeduplicationReport) -> list[str]:
    lines = [
        f"  classification:      {report.classification.value}",
        f"  idempotency outcome: {report.idempotency_outcome.value}",
        f"  reason codes:        {', '.join(report.reason_codes)}",
    ]
    if report.business_identity is not None:
        lines.append(
            f"  business identity:   vendor={report.business_identity.vendor_key!r} "
            f"invoice={report.business_identity.invoice_key!r}"
        )
    if report.content_sha256 is not None:
        lines.append(f"  content sha256:      {report.content_sha256[:16]}...")
    if report.existing_record_id is not None:
        lines.append(f"  existing record:     {report.existing_record_id[:12]}...")
    for conflict in report.conflicts:
        lines.append(
            f"  conflict:            {conflict.field_name}: existing={conflict.existing_value} "
            f"candidate={conflict.candidate_value}"
        )
    if report.original_execution_id is not None:
        lines.append(f"  original execution:  {report.original_execution_id[:12]}...")
    lines.append(f"  registered now:      {report.registered}")
    lines.append(
        f"  financial_approval={report.financial_approval} payment_action={report.payment_action}"
    )
    return lines


def main() -> int:
    print("AWRE offline deduplication and idempotency demo")
    print(
        "All extraction results are SIMULATED by an offline scripted provider. They are not Gemini output."
    )
    print("The registry is in memory only and is discarded when this process exits.")
    print(
        "Registering an invoice means 'seen', not approved. No payment is ever initiated."
    )
    print()

    registry = InMemoryRegistry()
    service = DeduplicationService(registry)
    summary: list[tuple[str, str, str, int]] = []
    all_as_expected = True

    with tempfile.TemporaryDirectory(prefix="awre-dedup-demo-") as scratch:
        for step in STEPS:
            fixture = _fixture(step.fixture)
            source = REPO_ROOT / fixture["source_path"]
            if step.rename_to is not None:
                renamed = Path(scratch) / step.rename_to
                shutil.copyfile(source, renamed)
                source = renamed
            result = _run_pipeline(fixture, source)
            report = service.process(result, step.key)
            size = registry.record_count()

            print("=" * 78)
            print(step.title)
            print("=" * 78)
            print(f"  file:                {source.name}")
            print(f"  idempotency key:     {step.key}")
            print(
                f"  simulated provider:  {result.evidence.provider_name} (mode={result.evidence.mode}, "
                f"mock_generated={result.evidence.mock_generated})"
            )
            for line in _describe(report):
                print(line)
            print(f"  REGISTRY SIZE AFTER: {size}")
            matches = (
                report.classification is step.expect_classification
                and report.idempotency_outcome is step.expect_idempotency
                and size == step.expect_registry_size
            )
            all_as_expected = all_as_expected and matches
            print(f"  as expected:         {'yes' if matches else 'NO'}")
            print()
            summary.append(
                (
                    step.title.split(".")[0],
                    report.classification.value,
                    report.idempotency_outcome.value,
                    size,
                )
            )

    print("=" * 78)
    print("Summary")
    print("=" * 78)
    print(f"{'step':<5}{'classification':<24}{'idempotency':<18}registry size")
    for number, classification, idempotency, size in summary:
        print(f"{number:<5}{classification:<24}{idempotency:<18}{size}")
    print()
    print(
        "All steps matched the independently written expectations:",
        "yes" if all_as_expected else "NO",
    )
    return 0 if all_as_expected else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Offline foundation demo.

One command, no API key, simulated provider output only. A verified outcome
is not financial approval.
"""

from __future__ import annotations

import json
from pathlib import Path

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]


class SimulatedProvider:
    name = "simulated"
    mode = "mock"
    model = None

    def __init__(self, raw_text: str) -> None:
        self.raw_text = raw_text

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            raw_text=self.raw_text,
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            mock_generated=True,
        )


def _field(value: str | None, quote: str | None, page: int | None = 1) -> dict:
    return {
        "value": value,
        "quote": quote,
        "page": page,
        "uncertain": False,
        "uncertainty_reason": None,
    }


def _print(title: str, result) -> None:
    print(f"=== {title} ===")
    print("simulated_provider_output:", True)
    print("provider_mode:", result.evidence.mode)
    print("provider_name:", result.evidence.provider_name)
    print("mock_generated:", result.evidence.mock_generated)
    print("document_id:", result.evidence.document_id)
    print("foundation_outcome:", result.outcome.value)
    print("financial_approval:", result.evidence.financial_approval)
    print("payment_action:", result.evidence.payment_action)
    if result.extraction is not None:
        print("extraction_status:", result.extraction.status.state.value)
        if result.extraction.invoice is not None:
            print(
                "extracted_total_amount:", result.extraction.invoice.total_amount.value
            )
            print("extracted_currency:", result.extraction.invoice.currency.value)
    if result.verification is not None:
        print("verification_outcome:", result.verification.outcome.value)
        for item in result.verification.field_results:
            if item.field_name in {"total_amount", "currency"}:
                print(
                    "field:",
                    item.field_name,
                    "status:",
                    item.status.value,
                    "reason:",
                    item.reason_code,
                    "extracted:",
                    item.original_extracted_value,
                    "source:",
                    item.observed_source_value,
                )
    print("review_reasons:", ", ".join(result.review_reasons) or "(none)")
    if result.evidence.error_category:
        print("error_category:", result.evidence.error_category)
    print()


def main() -> None:
    print("AWRE offline foundation demo")
    print("All extraction results below are simulated provider output.")
    print("A verified outcome is not financial approval.")
    print()
    matching = REPO_ROOT / "samples/invoices/matching-invoice-001.txt"
    _print(
        "correct extraction",
        FoundationPipeline(MockExtractionProvider("success_invoice")).run(
            matching, kind=DocumentKind.INVOICE
        ),
    )
    _print(
        "wrong amount",
        FoundationPipeline(MockExtractionProvider("incorrect_amount")).run(
            matching, kind=DocumentKind.INVOICE
        ),
    )
    subtotal_payload = {
        "invoice_id": _field("INV-B-001", "Invoice ID: INV-B-001"),
        "vendor_name": _field(
            "Northwind Demo Supplies LLC", "Vendor: Northwind Demo Supplies LLC"
        ),
        "invoice_date": _field("2026-03-02", "Invoice Date: 2026-03-02"),
        "currency": _field("USD", "Currency: USD"),
        "total_amount": _field("1800.00", "Subtotal: 1800.00"),
        "contract_reference": _field("CTR-1001", "Contract Reference: CTR-1001"),
    }
    _print(
        "genuine evidence supporting the wrong field",
        FoundationPipeline(SimulatedProvider(json.dumps(subtotal_payload))).run(
            REPO_ROOT / "samples/invoices/ver-b-subtotal-fees-total-001.txt",
            kind=DocumentKind.INVOICE,
        ),
    )
    _print(
        "fabricated evidence",
        FoundationPipeline(MockExtractionProvider("fabricated_evidence")).run(
            matching, kind=DocumentKind.INVOICE
        ),
    )
    _print(
        "provider timeout",
        FoundationPipeline(MockExtractionProvider("timeout")).run(
            matching, kind=DocumentKind.INVOICE
        ),
    )
    conflicting = {
        "invoice_id": _field("INV-C-001", "Invoice ID: INV-C-001"),
        "vendor_name": _field(
            "Northwind Demo Supplies LLC", "Vendor: Northwind Demo Supplies LLC"
        ),
        "invoice_date": _field("2026-03-03", "Invoice Date: 2026-03-03"),
        "currency": _field("USD", "Currency: USD"),
        "total_amount": _field("2100.00", "Total Amount: 2100.00"),
        "contract_reference": _field("CTR-1001", "Contract Reference: CTR-1001"),
    }
    _print(
        "ambiguous source data",
        FoundationPipeline(SimulatedProvider(json.dumps(conflicting))).run(
            REPO_ROOT / "samples/invoices/ver-c-conflicting-totals-001.txt",
            kind=DocumentKind.INVOICE,
        ),
    )


if __name__ == "__main__":
    main()

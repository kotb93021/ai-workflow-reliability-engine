#!/usr/bin/env python3
"""Offline verification demo.

Uses simulated provider output only. Does not use the network, credentials,
or a dashboard. Simulated extraction is labeled as simulated.
"""

from __future__ import annotations

import json
from pathlib import Path

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.extraction.service import ExtractionService
from awre.ingestion.loader import ingest_document
from awre.schemas.document import DocumentKind
from awre.validation.service import VerificationService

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
            usage=None,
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


def _invoice_payload(**overrides: dict) -> str:
    payload = {
        "invoice_id": _field("INV-B-001", "Invoice ID: INV-B-001"),
        "vendor_name": _field(
            "Northwind Demo Supplies LLC", "Vendor: Northwind Demo Supplies LLC"
        ),
        "invoice_date": _field("2026-03-02", "Invoice Date: 2026-03-02"),
        "currency": _field("USD", "Currency: USD"),
        "total_amount": _field("2100.00", "Total Amount: 2100.00"),
        "contract_reference": _field("CTR-1001", "Contract Reference: CTR-1001"),
    }
    payload.update(overrides)
    return json.dumps(payload)


def _print_case(title: str, ingested, outcome, report) -> None:
    print(f"=== {title} ===")
    print("provider_mode:", outcome.evidence.mode)
    print("provider_name:", outcome.evidence.provider_name)
    print("simulated_provider_output:", True)
    print("extraction_status:", outcome.result.status.state.value)
    invoice = outcome.result.invoice
    if invoice is not None:
        print("extracted_invoice_id:", invoice.invoice_id.value)
        print("extracted_currency:", invoice.currency.value)
        print("extracted_total_amount:", invoice.total_amount.value)
    print("verification_outcome:", report.outcome.value)
    print("financial_approval:", report.financial_approval)
    print("payment_action:", report.payment_action)
    for item in report.field_results:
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
    print("review_reasons:", ", ".join(report.review_reasons) or "(none)")
    print()


def _run(path: str, provider, title: str) -> None:
    ingested = ingest_document(REPO_ROOT / path, kind=DocumentKind.INVOICE)
    outcome = ExtractionService(provider).extract(ingested, kind=DocumentKind.INVOICE)
    report = VerificationService().verify(
        ingested,
        outcome.result,
        extraction_execution_id=outcome.evidence.execution_id,
    )
    _print_case(title, ingested, outcome, report)


def main() -> None:
    print("AWRE offline verification demo")
    print("All extraction results below are simulated provider output.")
    print("A verified outcome is not financial approval.")
    print()
    matching = "samples/invoices/matching-invoice-001.txt"
    _run(matching, MockExtractionProvider("success_invoice"), "correct extraction")
    _run(matching, MockExtractionProvider("incorrect_amount"), "wrong amount")
    _run(
        "samples/invoices/ver-b-subtotal-fees-total-001.txt",
        SimulatedProvider(
            _invoice_payload(
                total_amount=_field("2100.00", "Subtotal: 1800.00"),
            )
        ),
        "valid evidence supporting the wrong field",
    )
    _run(matching, MockExtractionProvider("fabricated_evidence"), "fabricated evidence")
    _run(matching, MockExtractionProvider("wrong_currency"), "wrong currency")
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
    _run(
        "samples/invoices/ver-c-conflicting-totals-001.txt",
        SimulatedProvider(json.dumps(conflicting)),
        "ambiguous source values",
    )


if __name__ == "__main__":
    main()

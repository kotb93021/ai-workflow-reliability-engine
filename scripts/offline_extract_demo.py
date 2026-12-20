#!/usr/bin/env python3
"""Offline mock extraction demo. Does not use the network or credentials."""

from __future__ import annotations

from pathlib import Path

from awre.extraction.providers.mock import MockExtractionProvider
from awre.extraction.service import ExtractionService
from awre.ingestion.loader import ingest_document
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ingested = ingest_document(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    outcome = ExtractionService(MockExtractionProvider("success_invoice")).extract(
        ingested,
        kind=DocumentKind.INVOICE,
    )
    invoice = outcome.result.invoice
    print("mode:", outcome.evidence.mode)
    print("provider:", outcome.evidence.provider_name)
    print("document_id:", outcome.evidence.document_id)
    print("status:", outcome.result.status.state.value)
    print("invoice_id:", None if invoice is None else invoice.invoice_id.value)
    print("total_amount:", None if invoice is None else invoice.total_amount.value)
    print("factual_accuracy_verified:", outcome.result.factual_accuracy_verified)


if __name__ == "__main__":
    main()

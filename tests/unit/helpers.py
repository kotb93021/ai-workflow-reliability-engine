"""Shared constructors for schema unit tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from awre.schemas.contract import ContractExtraction
from awre.schemas.document import DocumentKind, DocumentMetadata
from awre.schemas.evidence import SourceEvidenceReference
from awre.schemas.fields import ExtractedField, FieldPresence
from awre.schemas.invoice import InvoiceExtraction
from awre.schemas.status import ProcessingState, ProcessingStatus

SYNTHETIC_SHA256 = "a" * 64


def evidence(document_id: str = "SYN-CONTRACT-001") -> SourceEvidenceReference:
    return SourceEvidenceReference(
        document_id=document_id,
        quote="Contract ID: CTR-1001",
        locator="line 3",
    )


def present(value: object, document_id: str = "SYN-CONTRACT-001") -> ExtractedField:
    return ExtractedField(
        presence=FieldPresence.PRESENT,
        value=value,
        evidence=[evidence(document_id)],
    )


def missing() -> ExtractedField:
    return ExtractedField(presence=FieldPresence.MISSING, value=None)


def uncertain(reason: str, value: object | None = None) -> ExtractedField:
    return ExtractedField(
        presence=FieldPresence.UNCERTAIN,
        value=value,
        uncertainty_reason=reason,
    )


def document_metadata(
    *,
    document_id: str = "SYN-CONTRACT-001",
    kind: DocumentKind = DocumentKind.CONTRACT,
    source_filename: str = "valid-contract-001.txt",
) -> DocumentMetadata:
    return DocumentMetadata(
        document_id=document_id,
        kind=kind,
        source_filename=source_filename,
        media_type="text/plain",
        content_sha256=SYNTHETIC_SHA256,
        byte_length=128,
        synthetic=True,
    )


def valid_contract() -> ContractExtraction:
    return ContractExtraction(
        contract_id=present("CTR-1001"),
        vendor_name=present("Northwind Demo Supplies LLC"),
        buyer_name=present("Contoso Example Buyer Ltd"),
        effective_date=present(date(2026, 1, 15)),
        currency=present("USD"),
        total_value=present(Decimal("1250.00")),
        payment_terms=present("Net 30"),
    )


def valid_invoice() -> InvoiceExtraction:
    return InvoiceExtraction(
        invoice_id=present("INV-2001", "SYN-INVOICE-001"),
        vendor_name=present("Northwind Demo Supplies LLC", "SYN-INVOICE-001"),
        invoice_date=present(date(2026, 2, 1), "SYN-INVOICE-001"),
        currency=present("USD", "SYN-INVOICE-001"),
        total_amount=present(Decimal("1250.00"), "SYN-INVOICE-001"),
        contract_reference=present("CTR-1001", "SYN-INVOICE-001"),
    )


def succeeded_status(run_id: str = "run-001") -> ProcessingStatus:
    return ProcessingStatus(
        run_id=run_id,
        state=ProcessingState.SUCCEEDED,
        review_required=False,
    )

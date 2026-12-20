"""Verification orchestration.

The service receives the original ingested document, the extraction result,
and the applicable rules. It does not mutate extracted values and does not
approve financial transactions.
"""

from __future__ import annotations

import uuid
from collections import Counter

from awre.ingestion.loader import IngestionResult
from awre.schemas.contract import ContractExtraction
from awre.schemas.document import DocumentKind
from awre.schemas.extraction import ExtractionResult
from awre.schemas.invoice import InvoiceExtraction
from awre.schemas.status import ProcessingState
from awre.validation.models import (
    DocumentVerificationOutcome,
    FieldVerificationResult,
    FieldVerificationStatus,
    VerificationReport,
)
from awre.validation.rules import DEFAULT_RULES, VerificationRules
from awre.validation.semantic import (
    VerifiableField,
    layout_is_supported,
    parse_labeled_values,
    verify_field,
)


def _payload_fields(
    extraction: ExtractionResult,
) -> tuple[DocumentKind, dict[str, VerifiableField]]:
    if extraction.invoice is not None:
        invoice: InvoiceExtraction = extraction.invoice
        return DocumentKind.INVOICE, {
            "invoice_id": invoice.invoice_id,
            "vendor_name": invoice.vendor_name,
            "invoice_date": invoice.invoice_date,
            "currency": invoice.currency,
            "total_amount": invoice.total_amount,
            "contract_reference": invoice.contract_reference,
        }
    if extraction.contract is not None:
        contract: ContractExtraction = extraction.contract
        return DocumentKind.CONTRACT, {
            "contract_id": contract.contract_id,
            "vendor_name": contract.vendor_name,
            "buyer_name": contract.buyer_name,
            "effective_date": contract.effective_date,
            "currency": contract.currency,
            "total_value": contract.total_value,
            "payment_terms": contract.payment_terms,
        }
    return extraction.document.kind, {}


def _counts(results: list[FieldVerificationResult]) -> dict[str, int]:
    counter = Counter(item.status.value for item in results)
    return {
        status.value: int(counter.get(status.value, 0))
        for status in FieldVerificationStatus
    }


def _failed_report(
    *,
    ingested: IngestionResult,
    extraction_execution_id: str,
    rules: VerificationRules,
    reason: str,
) -> VerificationReport:
    return VerificationReport(
        verification_run_id=uuid.uuid4().hex,
        extraction_execution_id=extraction_execution_id,
        document_id=ingested.metadata.document_id,
        content_sha256=ingested.metadata.content_sha256,
        rules_version=rules.version,
        outcome=DocumentVerificationOutcome.VERIFICATION_FAILED,
        field_results=[],
        field_counts_by_status=_counts([]),
        review_reasons=[reason],
        financial_approval=False,
        payment_action=False,
    )


def _identity_failure(
    ingested: IngestionResult,
    extraction: ExtractionResult,
) -> str | None:
    if extraction.document.document_id != ingested.metadata.document_id:
        return "IDENTITY_MISMATCH"
    if extraction.document.content_sha256 != ingested.metadata.content_sha256:
        return "HASH_MISMATCH"
    if (
        ingested.metadata.kind is not DocumentKind.UNKNOWN
        and extraction.document.kind is not ingested.metadata.kind
    ):
        return "DOCUMENT_TYPE_MISMATCH"
    if extraction.document.kind not in {DocumentKind.INVOICE, DocumentKind.CONTRACT}:
        return "DOCUMENT_TYPE_MISMATCH"
    if (
        extraction.invoice is not None
        and extraction.document.kind is not DocumentKind.INVOICE
    ):
        return "DOCUMENT_TYPE_MISMATCH"
    if (
        extraction.contract is not None
        and extraction.document.kind is not DocumentKind.CONTRACT
    ):
        return "DOCUMENT_TYPE_MISMATCH"
    ingested_pages = ingested.metadata.page_count
    extracted_pages = extraction.document.page_count
    if ingested_pages is None or extracted_pages is None:
        return "PAGE_BOUNDARY_MISMATCH"
    if ingested_pages != extracted_pages or ingested_pages != len(ingested.pages):
        return "PAGE_BOUNDARY_MISMATCH"
    if (
        ingested.pages[0].page_number != 1
        or ingested.pages[-1].page_number != ingested_pages
    ):
        return "PAGE_BOUNDARY_MISMATCH"
    return None


class VerificationService:
    """Independently verify extraction against the original ingested document."""

    def __init__(self, rules: VerificationRules | None = None) -> None:
        self._rules = DEFAULT_RULES if rules is None else rules

    def verify(
        self,
        ingested: IngestionResult,
        extraction: ExtractionResult,
        *,
        extraction_execution_id: str,
        rules: VerificationRules | None = None,
    ) -> VerificationReport:
        active_rules = self._rules if rules is None else rules
        if extraction.status.state is ProcessingState.FAILED:
            return _failed_report(
                ingested=ingested,
                extraction_execution_id=extraction_execution_id,
                rules=active_rules,
                reason="EXTRACTION_FAILED",
            )

        identity_reason = _identity_failure(ingested, extraction)
        if identity_reason is not None:
            return _failed_report(
                ingested=ingested,
                extraction_execution_id=extraction_execution_id,
                rules=active_rules,
                reason=identity_reason,
            )

        kind, fields = _payload_fields(extraction)
        if kind not in {DocumentKind.INVOICE, DocumentKind.CONTRACT} or not fields:
            return _failed_report(
                ingested=ingested,
                extraction_execution_id=extraction_execution_id,
                rules=active_rules,
                reason="DOCUMENT_TYPE_MISMATCH",
            )

        labeled = parse_labeled_values(ingested)
        supported = layout_is_supported(ingested, kind, active_rules)
        field_results = [
            verify_field(
                ingested=ingested,
                kind=kind,
                field_name=field_name,
                field=field,
                labeled=labeled,
                rules=active_rules,
                layout_supported=supported,
            )
            for field_name, field in fields.items()
        ]

        required = active_rules.required_fields(kind)
        required_results = [
            item for item in field_results if item.field_name in required
        ]
        review_reasons = [
            f"{item.field_name}:{item.reason_code}"
            for item in field_results
            if item.status is not FieldVerificationStatus.VERIFIED
        ]
        fully_verified = bool(required_results) and all(
            item.status is FieldVerificationStatus.VERIFIED for item in required_results
        )
        optional_blocking = [
            item
            for item in field_results
            if item.field_name not in required
            and item.status is not FieldVerificationStatus.VERIFIED
        ]
        extraction_blocks_verification = extraction.status.review_required
        if extraction_blocks_verification:
            review_reasons.append("EXTRACTION_REVIEW_REQUIRED")
        if (
            fully_verified
            and not optional_blocking
            and not extraction_blocks_verification
        ):
            outcome = DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
        else:
            outcome = DocumentVerificationOutcome.REVIEW_REQUIRED

        return VerificationReport(
            verification_run_id=uuid.uuid4().hex,
            extraction_execution_id=extraction_execution_id,
            document_id=ingested.metadata.document_id,
            content_sha256=ingested.metadata.content_sha256,
            rules_version=active_rules.version,
            outcome=outcome,
            field_results=field_results,
            field_counts_by_status=_counts(field_results),
            review_reasons=review_reasons,
            financial_approval=False,
            payment_action=False,
        )

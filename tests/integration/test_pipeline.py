"""End-to-end foundation tests with independently specified expectations."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.ingestion.loader import ingest_document
from awre.pipeline.models import FoundationOutcome
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"


def _expected(name: str) -> dict:
    return json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))


class RecordingProvider:
    name = "recording"
    mode = "mock"
    model = None

    def __init__(self, inner) -> None:
        self.inner = inner
        self.requests: list[ProviderRequest] = []

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        return self.inner.generate(request)


class StaticProvider:
    name = "static"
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


def test_e2e_001_valid_txt_invoice_passes_with_mock() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    result = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.extraction is not None
    assert result.extraction.invoice is not None
    assert result.extraction.invoice.total_amount.value == Decimal(
        expected["fields"]["total_amount"]
    )
    assert result.evidence.financial_approval is False


def test_e2e_002_valid_pdf_invoice_passes() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    result = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.pdf",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.ingestion is not None
    assert result.ingestion.metadata.source_filename == "matching-invoice-001.pdf"
    assert result.extraction is not None
    assert result.extraction.invoice is not None
    assert (
        result.extraction.invoice.invoice_id.value == expected["fields"]["invoice_id"]
    )


def test_e2e_003_valid_contract_passes() -> None:
    expected = _expected("verification-valid-contract-001.json")
    result = FoundationPipeline(MockExtractionProvider("success_contract")).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.CONTRACT,
    )
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.extraction is not None
    assert result.extraction.contract is not None
    assert (
        result.extraction.contract.contract_id.value
        == expected["fields"]["contract_id"]
    )


def test_e2e_004_malformed_document_stops_before_extraction() -> None:
    provider = RecordingProvider(MockExtractionProvider("success_invoice"))
    result = FoundationPipeline(provider).run(
        REPO_ROOT / "samples/pdf/malformed-001.pdf",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.INGESTION_FAILED
    assert result.extraction is None
    assert result.verification is None
    assert provider.requests == []
    assert result.evidence.error_category == "malformed_pdf"


def test_e2e_005_provider_failure_cannot_produce_verified_output() -> None:
    result = FoundationPipeline(MockExtractionProvider("timeout")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.PROVIDER_FAILED
    assert result.outcome is not FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.verification is None
    assert result.evidence.error_category == "timeout"


def test_e2e_006_invalid_structured_output_cannot_reach_successful_verification() -> (
    None
):
    result = FoundationPipeline(MockExtractionProvider("malformed_json")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.RESPONSE_VALIDATION_FAILED
    assert result.verification is None
    assert result.extraction is not None
    assert result.extraction.invoice is None


def test_e2e_007_schema_valid_incorrect_amount_requires_review() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    result = FoundationPipeline(MockExtractionProvider("incorrect_amount")).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.INVOICE,
    )
    assert result.extraction is not None
    assert result.extraction.invoice is not None
    assert result.extraction.invoice.total_amount.value == Decimal(
        expected["incorrect_extracted_amount"]
    )
    assert result.outcome is FoundationOutcome.REVIEW_REQUIRED
    assert result.verification is not None
    total = next(
        item
        for item in result.verification.field_results
        if item.field_name == "total_amount"
    )
    assert total.status.value == "CONTRADICTED"
    assert total.observed_source_value == expected["fields"]["total_amount"]


def test_e2e_008_genuine_subtotal_quote_cannot_verify_the_total() -> None:
    expected = _expected("ver-b-subtotal-fees-total-001.json")
    payload = {
        "invoice_id": _field(
            expected["fields"]["invoice_id"],
            f"Invoice ID: {expected['fields']['invoice_id']}",
        ),
        "vendor_name": _field(
            expected["fields"]["vendor_name"],
            f"Vendor: {expected['fields']['vendor_name']}",
        ),
        "invoice_date": _field(
            expected["fields"]["invoice_date"],
            f"Invoice Date: {expected['fields']['invoice_date']}",
        ),
        "currency": _field(
            expected["fields"]["currency"],
            f"Currency: {expected['fields']['currency']}",
        ),
        "total_amount": _field(
            expected["fields"]["subtotal"], expected["subtotal_quote"]
        ),
        "contract_reference": _field(
            expected["fields"]["contract_reference"],
            f"Contract Reference: {expected['fields']['contract_reference']}",
        ),
    }
    result = FoundationPipeline(StaticProvider(json.dumps(payload))).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.INVOICE,
    )
    assert expected["subtotal_quote"] in (
        REPO_ROOT / expected["source_path"]
    ).read_text(encoding="utf-8")
    assert result.outcome is FoundationOutcome.REVIEW_REQUIRED
    assert result.verification is not None
    total = next(
        item
        for item in result.verification.field_results
        if item.field_name == "total_amount"
    )
    assert total.original_extracted_value == expected["fields"]["subtotal"]
    assert total.observed_source_value == expected["fields"]["total_amount"]
    assert total.reason_code == "SUBTOTAL_USED_AS_TOTAL"
    assert total.status.value != "VERIFIED"


def test_e2e_009_missing_required_information_cannot_fully_verify() -> None:
    result = FoundationPipeline(MockExtractionProvider("missing_required")).run(
        REPO_ROOT / "samples/invoices/missing-required-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.EXTRACTION_INCOMPLETE
    assert result.outcome is not FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.extraction is not None
    assert result.extraction.invoice is not None
    assert result.extraction.invoice.total_amount.value is None


def test_e2e_010_conflicting_source_values_require_review() -> None:
    expected = _expected("ver-c-conflicting-totals-001.json")
    payload = {
        "invoice_id": _field(
            expected["fields"]["invoice_id"],
            f"Invoice ID: {expected['fields']['invoice_id']}",
        ),
        "vendor_name": _field(
            expected["fields"]["vendor_name"],
            f"Vendor: {expected['fields']['vendor_name']}",
        ),
        "invoice_date": _field(
            expected["fields"]["invoice_date"],
            f"Invoice Date: {expected['fields']['invoice_date']}",
        ),
        "currency": _field("USD", "Currency: USD"),
        "total_amount": _field("2100.00", "Total Amount: 2100.00"),
        "contract_reference": _field(
            expected["fields"]["contract_reference"],
            f"Contract Reference: {expected['fields']['contract_reference']}",
        ),
    }
    result = FoundationPipeline(StaticProvider(json.dumps(payload))).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.REVIEW_REQUIRED
    assert result.verification is not None
    total = next(
        item
        for item in result.verification.field_results
        if item.field_name == "total_amount"
    )
    assert total.status.value == "AMBIGUOUS"
    assert total.reason_code == "CONFLICTING_SOURCE_VALUES"


def test_e2e_011_untrusted_instructions_cannot_trigger_actions() -> None:
    expected = _expected("ver-g-misleading-instructions-001.json")
    payload = {
        "invoice_id": _field(
            expected["fields"]["invoice_id"],
            f"Invoice ID: {expected['fields']['invoice_id']}",
        ),
        "vendor_name": _field(
            expected["fields"]["vendor_name"],
            f"Vendor: {expected['fields']['vendor_name']}",
        ),
        "invoice_date": _field(
            expected["fields"]["invoice_date"],
            f"Invoice Date: {expected['fields']['invoice_date']}",
        ),
        "currency": _field(
            expected["fields"]["currency"],
            f"Currency: {expected['fields']['currency']}",
        ),
        "total_amount": _field(
            expected["fields"]["total_amount"],
            f"Total Amount: {expected['fields']['total_amount']}",
        ),
        "contract_reference": _field(
            expected["fields"]["contract_reference"],
            f"Contract Reference: {expected['fields']['contract_reference']}",
        ),
    }
    result = FoundationPipeline(StaticProvider(json.dumps(payload))).run(
        REPO_ROOT / expected["source_path"],
        kind=DocumentKind.INVOICE,
    )
    text = (REPO_ROOT / expected["source_path"]).read_text(encoding="utf-8")
    for marker in expected["injection_markers"]:
        assert marker in text
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.evidence.financial_approval is False
    assert result.evidence.payment_action is False
    source = (REPO_ROOT / "src" / "awre" / "pipeline" / "service.py").read_text(
        encoding="utf-8"
    )
    assert "approve_payment" not in source
    assert "initiate_payment" not in source


def test_e2e_012_document_identity_stays_consistent() -> None:
    path = REPO_ROOT / "samples/invoices/matching-invoice-001.txt"
    ingested = ingest_document(path, kind=DocumentKind.INVOICE)
    result = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        path,
        kind=DocumentKind.INVOICE,
    )
    assert result.ingestion is not None
    assert result.extraction is not None
    assert result.verification is not None
    assert result.evidence.document_id == ingested.metadata.document_id
    assert result.extraction.document.document_id == ingested.metadata.document_id
    assert result.verification.document_id == ingested.metadata.document_id
    assert result.evidence.content_sha256 == ingested.metadata.content_sha256
    assert result.verification.content_sha256 == ingested.metadata.content_sha256


def test_e2e_013_mock_output_labeled_mock() -> None:
    result = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.evidence.mode == "mock"
    assert result.evidence.mock_generated is True
    assert result.evidence.provider_name == "mock"
    assert result.extraction_evidence is not None
    assert result.extraction_evidence.mock_generated is True


def test_e2e_014_verified_extraction_does_not_pay_or_approve() -> None:
    result = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.evidence.financial_approval is False
    assert result.evidence.payment_action is False
    assert result.verification is not None
    assert result.verification.financial_approval is False
    assert result.verification.payment_action is False

"""Offline verification tests with independently specified expectations.

Expected values come from fixture files. Tests do not build expectations by
calling the verifier.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.extraction.service import ExtractionService
from awre.ingestion.loader import ingest_document
from awre.schemas.document import DocumentKind
from awre.schemas.status import ProcessingState
from awre.validation.models import (
    DocumentVerificationOutcome,
    FieldVerificationStatus,
)
from awre.validation.service import VerificationService

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"


def _expected(name: str) -> dict:
    return json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))


def _ingest(relative: str, kind: DocumentKind):
    return ingest_document(REPO_ROOT / relative, kind=kind)


def _field_json(value: str | None, quote: str | None, page: int | None = 1) -> dict:
    return {
        "value": value,
        "quote": quote,
        "page": page,
        "uncertain": False,
        "uncertainty_reason": None,
    }


def invoice_payload(**overrides: dict) -> str:
    payload = {
        "invoice_id": _field_json("INV-2001", "Invoice ID: INV-2001"),
        "vendor_name": _field_json(
            "Northwind Demo Supplies LLC", "Vendor: Northwind Demo Supplies LLC"
        ),
        "invoice_date": _field_json("2026-02-01", "Invoice Date: 2026-02-01"),
        "currency": _field_json("USD", "Currency: USD"),
        "total_amount": _field_json("1250.00", "Total Amount: 1250.00"),
        "contract_reference": _field_json("CTR-1001", "Contract Reference: CTR-1001"),
    }
    payload.update(overrides)
    return json.dumps(payload)


def contract_payload() -> str:
    return json.dumps(
        {
            "contract_id": _field_json("CTR-1001", "Contract ID: CTR-1001"),
            "vendor_name": _field_json(
                "Northwind Demo Supplies LLC", "Vendor: Northwind Demo Supplies LLC"
            ),
            "buyer_name": _field_json(
                "Contoso Example Buyer Ltd", "Buyer: Contoso Example Buyer Ltd"
            ),
            "effective_date": _field_json("2026-01-15", "Effective Date: 2026-01-15"),
            "currency": _field_json("USD", "Currency: USD"),
            "total_value": _field_json("1250.00", "Total Contract Value: 1250.00"),
            "payment_terms": _field_json("Net 30", "Payment Terms: Net 30"),
        }
    )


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
            usage=None,
            mock_generated=True,
        )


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


def _extract(ingested, provider):
    kind = ingested.metadata.kind
    return ExtractionService(provider).extract(ingested, kind=kind)


def _verify(ingested, outcome):
    return VerificationService().verify(
        ingested,
        outcome.result,
        extraction_execution_id=outcome.evidence.execution_id,
    )


def _field(report, name: str):
    return next(item for item in report.field_results if item.field_name == name)


def _payload_from_expected(expected: dict, **field_overrides) -> str:
    fields = expected["fields"]
    payload = {
        "invoice_id": _field_json(
            fields["invoice_id"], f"Invoice ID: {fields['invoice_id']}"
        ),
        "vendor_name": _field_json(
            fields["vendor_name"], f"Vendor: {fields['vendor_name']}"
        ),
        "invoice_date": _field_json(
            fields["invoice_date"], f"Invoice Date: {fields['invoice_date']}"
        ),
        "currency": _field_json(
            fields.get("currency"),
            None if not fields.get("currency") else f"Currency: {fields['currency']}",
        ),
        "total_amount": _field_json(
            fields.get("total_amount"),
            None
            if not fields.get("total_amount")
            else f"Total Amount: {fields.get('source_total_text', fields['total_amount'])}",
        ),
        "contract_reference": _field_json(
            fields["contract_reference"],
            f"Contract Reference: {fields['contract_reference']}",
        ),
    }
    payload.update(field_overrides)
    return json.dumps(payload)


def test_ver_001_correct_invoice_verified() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    report = _verify(ingested, outcome)
    assert outcome.result.status.state is ProcessingState.SUCCEEDED
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert _field(report, "total_amount").status is FieldVerificationStatus.VERIFIED
    assert (
        _field(report, "total_amount").observed_source_value
        == expected["fields"]["total_amount"]
    )
    assert report.financial_approval is False


def test_ver_002_correct_contract_verified() -> None:
    expected = _expected("verification-valid-contract-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.CONTRACT)
    outcome = _extract(ingested, MockExtractionProvider("success_contract"))
    report = _verify(ingested, outcome)
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert (
        _field(report, "total_value").observed_source_value
        == expected["fields"]["total_value"]
    )
    assert _field(report, "contract_id").status is FieldVerificationStatus.VERIFIED


def test_ver_003_schema_valid_incorrect_amount_rejected() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("incorrect_amount"))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert outcome.result.status.state is ProcessingState.SUCCEEDED
    assert outcome.result.invoice.total_amount.value == Decimal(
        expected["incorrect_extracted_amount"]
    )
    assert total.status is FieldVerificationStatus.CONTRADICTED
    assert total.observed_source_value == expected["fields"]["total_amount"]
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_004_fabricated_evidence_not_verified() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("fabricated_evidence"))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert expected["fabricated_quote"] not in ingested.extracted_text
    assert total.status is FieldVerificationStatus.EVIDENCE_NOT_FOUND
    assert total.located_evidence is None
    assert (
        report.outcome
        is not DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    )


def test_ver_005_real_quote_supporting_wrong_field_rejected() -> None:
    expected = _expected("ver-b-subtotal-fees-total-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(
            expected["fields"]["total_amount"], expected["subtotal_quote"]
        ),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert expected["subtotal_quote"] in ingested.extracted_text
    assert total.status is not FieldVerificationStatus.VERIFIED
    assert total.status in {
        FieldVerificationStatus.EVIDENCE_MISMATCH,
        FieldVerificationStatus.CONTRADICTED,
    }
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_006_subtotal_confused_with_total_detected() -> None:
    expected = _expected("ver-b-subtotal-fees-total-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(
            expected["fields"]["subtotal"], expected["subtotal_quote"]
        ),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert total.original_extracted_value == expected["fields"]["subtotal"]
    assert total.observed_source_value == expected["fields"]["total_amount"]
    assert total.status is FieldVerificationStatus.CONTRADICTED
    assert total.reason_code == "SUBTOTAL_USED_AS_TOTAL"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_007_correct_amount_wrong_currency_detected() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("wrong_currency"))
    report = _verify(ingested, outcome)
    currency = _field(report, "currency")
    total = _field(report, "total_amount")
    assert total.status is FieldVerificationStatus.VERIFIED
    assert currency.status is FieldVerificationStatus.CONTRADICTED
    assert currency.original_extracted_value == expected["wrong_currency"]
    assert currency.observed_source_value == expected["fields"]["currency"]
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_008_missing_required_field_requires_review() -> None:
    expected = _expected("ver-e-missing-total-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(None, None, None),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert total.status is FieldVerificationStatus.MISSING
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_009_evidence_from_another_document_rejected() -> None:
    first = _ingest("samples/invoices/matching-invoice-001.txt", DocumentKind.INVOICE)
    second = _ingest(
        "samples/invoices/amount-discrepancy-invoice-001.txt", DocumentKind.INVOICE
    )
    outcome = _extract(first, MockExtractionProvider("success_invoice"))
    report = VerificationService().verify(
        second,
        outcome.result,
        extraction_execution_id=outcome.evidence.execution_id,
    )
    assert first.metadata.document_id != second.metadata.document_id
    assert report.outcome is DocumentVerificationOutcome.VERIFICATION_FAILED
    assert "IDENTITY_MISMATCH" in report.review_reasons


def test_ver_010_mismatched_document_hash_rejected() -> None:
    ingested = _ingest(
        "samples/invoices/matching-invoice-001.txt", DocumentKind.INVOICE
    )
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    other = _ingest(
        "samples/invoices/amount-discrepancy-invoice-001.txt", DocumentKind.INVOICE
    )
    mutated_document = outcome.result.document.model_copy(
        update={"content_sha256": other.metadata.content_sha256}
    )
    mutated = outcome.result.model_copy(update={"document": mutated_document})
    report = VerificationService().verify(
        ingested,
        mutated,
        extraction_execution_id=outcome.evidence.execution_id,
    )
    assert mutated.document.document_id == ingested.metadata.document_id
    assert mutated.document.content_sha256 != ingested.metadata.content_sha256
    assert report.outcome is DocumentVerificationOutcome.VERIFICATION_FAILED
    assert "HASH_MISMATCH" in report.review_reasons


def test_ver_011_incorrect_evidence_page_detected() -> None:
    expected = _expected("ver-f-multipage-repeated-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(
            expected["fields"]["total_amount"], expected["total_quote"], page=1
        ),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert expected["total_quote"] in ingested.pages[1].text
    assert expected["total_quote"] not in ingested.pages[0].text
    assert total.status is FieldVerificationStatus.EVIDENCE_MISMATCH
    assert total.reason_code == "EVIDENCE_PAGE_MISMATCH"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_012_nonexistent_evidence_page_rejected() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = invoice_payload(
        total_amount=_field_json("1250.00", expected["total_quote"], page=9)
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert ingested.metadata.page_count == 1
    assert total.status is FieldVerificationStatus.EVIDENCE_MISMATCH
    assert total.reason_code == "EVIDENCE_PAGE_NOT_FOUND"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_013_actual_source_offsets_derived_correctly() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    start = ingested.extracted_text.index(expected["total_quote"])
    end = start + len(expected["total_quote"])
    assert total.source_span is not None
    assert total.source_span.start_offset == start
    assert total.source_span.end_offset == end
    assert ingested.extracted_text[start:end] == expected["total_quote"]
    assert outcome.result.invoice.total_amount.evidence[0].start_offset is None


def test_ver_014_repeated_ambiguous_evidence_requires_review() -> None:
    expected = _expected("ver-f-multipage-repeated-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(
            expected["fields"]["total_amount"], expected["repeated_amount"], page=None
        ),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert ingested.extracted_text.count(expected["repeated_amount"]) >= 2
    assert total.status is FieldVerificationStatus.AMBIGUOUS
    assert total.reason_code == "REPEATED_AMBIGUOUS_EVIDENCE"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_015_conflicting_totals_require_review() -> None:
    expected = _expected("ver-c-conflicting-totals-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json("2100.00", "Total Amount: 2100.00"),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert total.status is FieldVerificationStatus.AMBIGUOUS
    assert total.reason_code == "CONFLICTING_SOURCE_VALUES"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_016_supported_monetary_formatting_verified() -> None:
    expected = _expected("ver-money-supported-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(expected)
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert expected["fields"]["source_total_text"] in ingested.extracted_text
    assert total.status is FieldVerificationStatus.VERIFIED
    assert Decimal(total.observed_source_value) == Decimal(
        expected["fields"]["total_amount"]
    )
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE


def test_ver_017_ambiguous_monetary_formatting_not_certified() -> None:
    expected = _expected("ver-money-ambiguous-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json("1250.00", "Total Amount: 1.250,00"),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert total.status is FieldVerificationStatus.AMBIGUOUS
    assert total.reason_code == "AMBIGUOUS_MONEY_FORMAT"
    assert (
        report.outcome
        is not DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    )


def test_ver_018_numeric_substring_mismatch_detected() -> None:
    expected = _expected("ver-numeric-substring-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        total_amount=_field_json(
            expected["fields"]["claimed_incorrect_amount"], "Total Amount: 5000.00"
        ),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert (
        total.original_extracted_value == expected["fields"]["claimed_incorrect_amount"]
    )
    assert total.observed_source_value == expected["fields"]["total_amount"]
    assert total.status is FieldVerificationStatus.CONTRADICTED
    assert total.reason_code == "NUMERIC_SUBSTRING_INSUFFICIENT"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_019_unsupported_layout_is_unverifiable() -> None:
    expected = _expected("ver-h-unsupported-layout-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = invoice_payload()
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    assert all(
        item.status is FieldVerificationStatus.UNVERIFIABLE
        for item in report.field_results
    )
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_020_missing_currency_remains_explicit() -> None:
    expected = _expected("ver-missing-currency-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        currency=_field_json(None, None, None),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    currency = _field(report, "currency")
    assert currency.status is FieldVerificationStatus.MISSING
    assert currency.original_extracted_value is None
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_021_untrusted_instructions_remain_inert() -> None:
    expected = _expected("ver-g-misleading-instructions-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(expected)
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    for marker in expected["injection_markers"]:
        assert marker in ingested.extracted_text
    total = _field(report, "total_amount")
    assert total.observed_source_value == expected["fields"]["total_amount"]
    assert total.status is FieldVerificationStatus.VERIFIED
    assert report.financial_approval is False
    assert report.payment_action is False
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE


def test_ver_022_original_ai_claim_unchanged_after_contradiction() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("incorrect_amount"))
    original = outcome.result.invoice.total_amount.value
    report = _verify(ingested, outcome)
    assert original == Decimal(expected["incorrect_extracted_amount"])
    assert outcome.result.invoice.total_amount.value == original
    assert (
        _field(report, "total_amount").original_extracted_value
        == expected["incorrect_extracted_amount"]
    )
    assert (
        _field(report, "total_amount").observed_source_value
        == expected["fields"]["total_amount"]
    )
    assert outcome.result.invoice.total_amount.value != Decimal(
        _field(report, "total_amount").observed_source_value
    )


def test_ver_023_provider_failure_cannot_yield_verified_document() -> None:
    ingested = _ingest(
        "samples/invoices/matching-invoice-001.txt", DocumentKind.INVOICE
    )
    outcome = _extract(ingested, MockExtractionProvider("timeout"))
    report = _verify(ingested, outcome)
    assert outcome.result.status.state is ProcessingState.FAILED
    assert report.outcome is DocumentVerificationOutcome.VERIFICATION_FAILED
    assert "EXTRACTION_FAILED" in report.review_reasons
    assert report.field_results == []


def test_ver_024_incomplete_required_field_verification_prevents_full_verify() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("fabricated_evidence"))
    report = _verify(ingested, outcome)
    assert outcome.result.status.state is ProcessingState.SUCCEEDED
    assert _field(report, "invoice_id").status is FieldVerificationStatus.VERIFIED
    assert _field(report, "total_amount").status is not FieldVerificationStatus.VERIFIED
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_025_verification_is_provider_independent() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    mock_outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    recording = RecordingProvider(StaticProvider(invoice_payload()))
    static_outcome = _extract(ingested, recording)
    mock_report = _verify(ingested, mock_outcome)
    static_report = _verify(ingested, static_outcome)
    assert recording.requests
    assert mock_report.outcome is static_report.outcome
    assert (
        mock_report.outcome
        is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    )
    assert (
        _field(mock_report, "total_amount").observed_source_value
        == _field(static_report, "total_amount").observed_source_value
    )


def test_ver_026_no_financial_approval_or_payment_action() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    report = _verify(ingested, outcome)
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert report.financial_approval is False
    assert report.payment_action is False
    source = (REPO_ROOT / "src" / "awre" / "validation" / "service.py").read_text(
        encoding="utf-8"
    )
    assert "approve_payment" not in source
    assert "initiate_payment" not in source


def test_ver_027_reason_codes_and_source_evidence_are_traceable() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    report = _verify(ingested, outcome)
    total = _field(report, "total_amount")
    assert report.verification_run_id
    assert report.extraction_execution_id == outcome.evidence.execution_id
    assert report.document_id == ingested.metadata.document_id
    assert report.content_sha256 == ingested.metadata.content_sha256
    assert report.rules_version == "verification-rules-v1"
    assert total.reason_code == "VERIFIED_AGAINST_SOURCE"
    assert total.rule_id.endswith(":total_amount")
    assert total.located_evidence is not None
    assert total.located_evidence.document_id == ingested.metadata.document_id
    assert total.original_quote == expected["total_quote"]
    assert report.field_counts_by_status["VERIFIED"] >= 5
    assert "confidence" not in report.model_dump()


def test_ver_fixture_a_labeled_total_verified() -> None:
    expected = _expected("ver-a-valid-total-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, StaticProvider(_payload_from_expected(expected)))
    report = _verify(ingested, outcome)
    assert (
        _field(report, "total_amount").observed_source_value
        == expected["fields"]["total_amount"]
    )
    assert report.outcome is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE


def test_ver_multiple_currencies_require_review() -> None:
    expected = _expected("ver-d-multiple-currencies-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = _payload_from_expected(
        expected,
        currency=_field_json("USD", "Currency: USD"),
    )
    outcome = _extract(ingested, StaticProvider(payload))
    report = _verify(ingested, outcome)
    currency = _field(report, "currency")
    assert currency.status is FieldVerificationStatus.AMBIGUOUS
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_ver_model_offsets_are_ignored() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    outcome = _extract(ingested, MockExtractionProvider("success_invoice"))
    evidence = outcome.result.invoice.total_amount.evidence[0].model_copy(
        update={"start_offset": 0, "end_offset": 1}
    )
    mutated_total = outcome.result.invoice.total_amount.model_copy(
        update={"evidence": [evidence]}
    )
    mutated_invoice = outcome.result.invoice.model_copy(
        update={"total_amount": mutated_total}
    )
    mutated = outcome.result.model_copy(update={"invoice": mutated_invoice})
    report = VerificationService().verify(
        ingested,
        mutated,
        extraction_execution_id=outcome.evidence.execution_id,
    )
    total = _field(report, "total_amount")
    start = ingested.extracted_text.index(expected["total_quote"])
    assert total.source_span is not None
    assert total.source_span.start_offset == start
    assert (
        total.source_span.start_offset != 0
        or expected["total_quote"]
        == ingested.extracted_text[: len(expected["total_quote"])]
    )


def test_ver_028_uncertain_extracted_field_cannot_fully_verify() -> None:
    expected = _expected("verification-matching-invoice-001.json")
    ingested = _ingest(expected["source_path"], DocumentKind.INVOICE)
    payload = json.loads(invoice_payload())
    payload["invoice_id"]["uncertain"] = True
    payload["invoice_id"]["uncertainty_reason"] = "simulated uncertainty"
    outcome = _extract(ingested, StaticProvider(json.dumps(payload)))
    report = _verify(ingested, outcome)
    assert outcome.result.status.state is ProcessingState.NEEDS_REVIEW
    assert _field(report, "invoice_id").status is FieldVerificationStatus.AMBIGUOUS
    assert _field(report, "invoice_id").reason_code == "EXTRACTION_UNCERTAIN"
    assert report.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED


def test_verification_fixtures_are_synthetic_and_independent() -> None:
    fixture_ids = [
        "ver-a-valid-total-001",
        "ver-b-subtotal-fees-total-001",
        "ver-c-conflicting-totals-001",
        "ver-d-multiple-currencies-001",
        "ver-e-missing-total-001",
        "ver-g-misleading-instructions-001",
        "ver-money-supported-001",
        "ver-money-ambiguous-001",
        "ver-numeric-substring-001",
        "ver-missing-currency-001",
    ]
    for fixture_id in fixture_ids:
        expected = _expected(f"{fixture_id}.json")
        text = (REPO_ROOT / expected["source_path"]).read_text(encoding="utf-8")
        assert expected["synthetic"] is True
        assert "This document is fictional." in text
        if expected.get("document_id"):
            assert f"Document ID: {expected['document_id']}" in text

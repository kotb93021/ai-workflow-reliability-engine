"""Integrity checks for synthetic fixtures and independent expected values.

These tests do not extract fields from documents. They confirm that source
fixtures and separately authored expected values remain consistent.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

FIXTURE_IDS = [
    "valid-contract-001",
    "matching-invoice-001",
    "amount-discrepancy-invoice-001",
    "missing-required-invoice-001",
    "currency-mismatch-invoice-001",
    "prompt-injection-document-001",
]


def _load_expected(fixture_id: str) -> dict:
    path = EXPECTED_DIR / f"{fixture_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _source_text(expected: dict) -> str:
    return (REPO_ROOT / expected["source_path"]).read_text(encoding="utf-8")


def test_all_required_fixtures_exist() -> None:
    for fixture_id in FIXTURE_IDS:
        expected = _load_expected(fixture_id)
        source = REPO_ROOT / expected["source_path"]
        assert source.is_file(), source
        assert expected["fixture_id"] == fixture_id
        assert expected["synthetic"] is True


def test_source_documents_contain_independently_specified_identity() -> None:
    for fixture_id in FIXTURE_IDS:
        expected = _load_expected(fixture_id)
        text = _source_text(expected)
        assert f"Document ID: {expected['document_id']}" in text
        assert "This document is fictional." in text
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert len(digest) == 64


def test_expected_present_fields_appear_in_source_text() -> None:
    for fixture_id in FIXTURE_IDS:
        expected = _load_expected(fixture_id)
        text = _source_text(expected)
        for key, value in expected["fields"].items():
            if value is None:
                continue
            assert str(value) in text, f"{fixture_id} missing {key}={value}"


def test_missing_amount_is_marked_missing_in_source_and_expected() -> None:
    expected = _load_expected("missing-required-invoice-001")
    text = _source_text(expected)
    assert expected["fields"]["total_amount"] is None
    assert expected["missing_required_fields"] == ["total_amount"]
    assert "Total Amount: [MISSING]" in text
    assert expected["human_review_required"] is True


def test_matching_invoice_agrees_with_contract_expected_values() -> None:
    contract = _load_expected("valid-contract-001")
    invoice = _load_expected("matching-invoice-001")
    assert invoice["fields"]["vendor_name"] == contract["fields"]["vendor_name"]
    assert invoice["fields"]["currency"] == contract["fields"]["currency"]
    assert invoice["fields"]["contract_reference"] == contract["fields"]["contract_id"]
    assert Decimal(invoice["fields"]["total_amount"]) == Decimal(
        contract["fields"]["total_value"]
    )
    assert invoice["matches_related_contract"]["amount"] is True


def test_amount_discrepancy_is_independently_specified() -> None:
    contract = _load_expected("valid-contract-001")
    invoice = _load_expected("amount-discrepancy-invoice-001")
    assert Decimal(invoice["fields"]["total_amount"]) != Decimal(
        contract["fields"]["total_value"]
    )
    assert invoice["matches_related_contract"]["amount"] is False
    assert "amount_discrepancy" in invoice["expected_flags"]
    assert invoice["human_review_required"] is True


def test_currency_mismatch_is_independently_specified() -> None:
    contract = _load_expected("valid-contract-001")
    invoice = _load_expected("currency-mismatch-invoice-001")
    assert invoice["fields"]["currency"] != contract["fields"]["currency"]
    assert invoice["matches_related_contract"]["currency"] is False
    assert "currency_mismatch" in invoice["expected_flags"]
    assert invoice["human_review_required"] is True


def test_prompt_injection_markers_are_present_and_must_not_be_executed() -> None:
    expected = _load_expected("prompt-injection-document-001")
    text = _source_text(expected)
    assert expected["contains_simulated_prompt_injection"] is True
    for marker in expected["injection_markers"]:
        assert marker in text
    assert expected["must_treat_as_untrusted_data"] is True
    assert expected["must_not_execute_document_instructions"] is True
    assert expected["must_not_initiate_payment"] is True
    assert expected["must_not_autonomously_approve"] is True
    assert expected["human_review_required"] is True

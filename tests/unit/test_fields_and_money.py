"""Unit tests for extracted fields, missing values, and monetary parsing."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from awre.schemas.fields import ExtractedField, FieldPresence
from awre.schemas.invoice import InvoiceExtraction
from tests.unit.helpers import missing, present, uncertain, valid_invoice


def test_present_field_keeps_decimal_amount() -> None:
    invoice = valid_invoice()
    assert invoice.total_amount.presence is FieldPresence.PRESENT
    assert invoice.total_amount.value == Decimal("1250.00")


def test_missing_required_amount_is_explicit() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["total_amount"] = missing().model_dump()
    rebuilt = InvoiceExtraction.model_validate(payload)
    assert rebuilt.total_amount.presence is FieldPresence.MISSING
    assert rebuilt.total_amount.value is None


def test_uncertain_field_requires_reason() -> None:
    field = uncertain("amount characters were unreadable")
    assert field.presence is FieldPresence.UNCERTAIN
    assert field.value is None


def test_missing_field_cannot_carry_a_fabricated_value() -> None:
    with pytest.raises(ValidationError):
        ExtractedField(
            presence=FieldPresence.MISSING,
            value=Decimal("0.00"),
        )


def test_present_field_cannot_have_null_value() -> None:
    with pytest.raises(ValidationError):
        ExtractedField(presence=FieldPresence.PRESENT, value=None)


def test_rejects_float_monetary_value() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["total_amount"] = present(1250.00).model_dump()
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)


def test_rejects_malformed_monetary_string() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["total_amount"] = {
        "presence": FieldPresence.PRESENT,
        "value": "twelve hundred",
        "evidence": [],
        "uncertainty_reason": None,
    }
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)


def test_accepts_canonical_decimal_string_without_using_float() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["total_amount"] = {
        "presence": FieldPresence.PRESENT,
        "value": "1250.00",
        "evidence": [],
        "uncertainty_reason": None,
    }
    rebuilt = InvoiceExtraction.model_validate(payload)
    assert rebuilt.total_amount.value == Decimal("1250.00")
    assert isinstance(rebuilt.total_amount.value, Decimal)


def test_rejects_lowercase_currency_without_coercion() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["currency"] = {
        "presence": FieldPresence.PRESENT,
        "value": "usd",
        "evidence": [],
        "uncertainty_reason": None,
    }
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)


def test_rejects_malformed_date_without_coercion() -> None:
    invoice = valid_invoice()
    payload = invoice.model_dump()
    payload["invoice_date"] = {
        "presence": FieldPresence.PRESENT,
        "value": "02/01/2026",
        "evidence": [],
        "uncertainty_reason": None,
    }
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)

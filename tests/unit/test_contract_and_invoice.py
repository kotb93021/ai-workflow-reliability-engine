"""Unit tests for contract and invoice extraction schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from awre.schemas.contract import ContractExtraction
from awre.schemas.invoice import InvoiceExtraction
from tests.unit.helpers import valid_contract, valid_invoice


def test_valid_contract_extraction() -> None:
    contract = valid_contract()
    assert contract.contract_id.value == "CTR-1001"
    assert contract.vendor_name.value == "Northwind Demo Supplies LLC"
    assert contract.total_value.value is not None


def test_valid_invoice_extraction() -> None:
    invoice = valid_invoice()
    assert invoice.invoice_id.value == "INV-2001"
    assert invoice.contract_reference.value == "CTR-1001"


def test_contract_rejects_missing_schema_keys() -> None:
    payload = valid_contract().model_dump()
    del payload["vendor_name"]
    with pytest.raises(ValidationError):
        ContractExtraction.model_validate(payload)


def test_invoice_rejects_empty_invoice_id() -> None:
    payload = valid_invoice().model_dump()
    payload["invoice_id"]["value"] = " "
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)


def test_invoice_rejects_extra_payment_instruction_field() -> None:
    payload = valid_invoice().model_dump()
    payload["approve_payment"] = True
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(payload)

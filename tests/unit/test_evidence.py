"""Unit tests for source evidence references."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from awre.schemas.evidence import SourceEvidenceReference


def test_valid_quote_and_locator() -> None:
    ref = SourceEvidenceReference(
        document_id="SYN-CONTRACT-001",
        quote="Total Contract Value: 1250.00",
        locator="line 8",
    )
    assert ref.document_id == "SYN-CONTRACT-001"
    assert ref.quote == "Total Contract Value: 1250.00"


def test_valid_character_span() -> None:
    ref = SourceEvidenceReference(
        document_id="SYN-INVOICE-001",
        start_offset=0,
        end_offset=16,
    )
    assert ref.start_offset == 0
    assert ref.end_offset == 16


def test_rejects_missing_locator_quote_and_span() -> None:
    with pytest.raises(ValidationError):
        SourceEvidenceReference(document_id="SYN-CONTRACT-001")


def test_rejects_partial_span() -> None:
    with pytest.raises(ValidationError):
        SourceEvidenceReference(document_id="SYN-CONTRACT-001", start_offset=4)


def test_rejects_inverted_span() -> None:
    with pytest.raises(ValidationError):
        SourceEvidenceReference(
            document_id="SYN-CONTRACT-001",
            start_offset=10,
            end_offset=2,
        )


def test_rejects_blank_quote() -> None:
    with pytest.raises(ValidationError):
        SourceEvidenceReference(document_id="SYN-CONTRACT-001", quote="  ")

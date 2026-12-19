"""Unit tests for document metadata."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from awre.schemas.document import DocumentKind, DocumentMetadata
from tests.unit.helpers import SYNTHETIC_SHA256, document_metadata


def test_valid_document_metadata() -> None:
    metadata = document_metadata()
    assert metadata.document_id == "SYN-CONTRACT-001"
    assert metadata.kind is DocumentKind.CONTRACT
    assert metadata.synthetic is True
    assert metadata.content_sha256 == SYNTHETIC_SHA256


def test_rejects_empty_document_id() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata(
            document_id="  ",
            kind=DocumentKind.INVOICE,
            source_filename="invoice.txt",
            media_type="text/plain",
            content_sha256=SYNTHETIC_SHA256,
            byte_length=10,
            synthetic=True,
        )


def test_rejects_malformed_sha256() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata(
            document_id="SYN-INVOICE-001",
            kind=DocumentKind.INVOICE,
            source_filename="invoice.txt",
            media_type="text/plain",
            content_sha256="not-a-hash",
            byte_length=10,
            synthetic=True,
        )


def test_rejects_negative_byte_length() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata(
            document_id="SYN-INVOICE-001",
            kind=DocumentKind.INVOICE,
            source_filename="invoice.txt",
            media_type="text/plain",
            content_sha256=SYNTHETIC_SHA256,
            byte_length=-1,
            synthetic=True,
        )


def test_rejects_string_kind_in_strict_mode() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata(
            document_id="SYN-INVOICE-001",
            kind="invoice",  # type: ignore[arg-type]
            source_filename="invoice.txt",
            media_type="text/plain",
            content_sha256=SYNTHETIC_SHA256,
            byte_length=10,
            synthetic=True,
        )


def test_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        DocumentMetadata(
            document_id="SYN-INVOICE-001",
            kind=DocumentKind.INVOICE,
            source_filename="invoice.txt",
            media_type="text/plain",
            content_sha256=SYNTHETIC_SHA256,
            byte_length=10,
            synthetic=True,
            unexpected="nope",  # type: ignore[call-arg]
        )

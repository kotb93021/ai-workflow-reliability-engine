"""Document identity and source metadata."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from awre.schemas.types import NonEmptyStr, Sha256Hex


class DocumentKind(str, Enum):
    CONTRACT = "contract"
    INVOICE = "invoice"
    UNKNOWN = "unknown"


class DocumentFormat(str, Enum):
    TXT = "txt"
    PDF = "pdf"


class DocumentMetadata(BaseModel):
    """Identity of a source document. Contents are untrusted data."""

    model_config = ConfigDict(strict=True, extra="forbid")

    document_id: NonEmptyStr
    kind: DocumentKind
    source_filename: NonEmptyStr
    media_type: NonEmptyStr
    content_sha256: Sha256Hex
    byte_length: int = Field(ge=0)
    synthetic: bool
    document_format: DocumentFormat | None = None
    page_count: int | None = Field(default=None, ge=1)

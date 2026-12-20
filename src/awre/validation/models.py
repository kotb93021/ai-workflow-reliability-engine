"""Verification result models.

A verified value is not an approved financial transaction. These models
record in-memory field and document outcomes only.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from awre.schemas.types import NonEmptyStr, Sha256Hex


class FieldVerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    CONTRADICTED = "CONTRADICTED"
    EVIDENCE_NOT_FOUND = "EVIDENCE_NOT_FOUND"
    EVIDENCE_MISMATCH = "EVIDENCE_MISMATCH"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    UNVERIFIABLE = "UNVERIFIABLE"


class DocumentVerificationOutcome(str, Enum):
    VERIFIED_WITHIN_SUPPORTED_SCOPE = "VERIFIED_WITHIN_SUPPORTED_SCOPE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


class SourceSpan(BaseModel):
    """Character span in stored extracted text. Offsets are 0-based, end exclusive."""

    model_config = ConfigDict(strict=True, extra="forbid")

    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    page_number: int = Field(ge=1)
    original_quote: str


class LocatedEvidence(BaseModel):
    """Evidence independently located in the current document."""

    model_config = ConfigDict(strict=True, extra="forbid")

    document_id: NonEmptyStr
    content_sha256: Sha256Hex
    page_number: int = Field(ge=1)
    span: SourceSpan
    original_quote: str
    match_kind: NonEmptyStr


class FieldVerificationResult(BaseModel):
    """Verification outcome for one extracted field."""

    model_config = ConfigDict(strict=True, extra="forbid")

    field_name: NonEmptyStr
    original_extracted_value: str | None
    observed_source_value: str | None
    status: FieldVerificationStatus
    reason_code: NonEmptyStr
    explanation: NonEmptyStr
    document_id: NonEmptyStr
    page_number: int | None = Field(default=None, ge=1)
    source_span: SourceSpan | None = None
    original_quote: str | None = None
    located_evidence: LocatedEvidence | None = None
    rule_id: NonEmptyStr


class VerificationReport(BaseModel):
    """In-memory verification result for one document."""

    model_config = ConfigDict(strict=True, extra="forbid")

    verification_run_id: NonEmptyStr
    extraction_execution_id: NonEmptyStr
    document_id: NonEmptyStr
    content_sha256: Sha256Hex
    rules_version: NonEmptyStr
    outcome: DocumentVerificationOutcome
    field_results: list[FieldVerificationResult]
    field_counts_by_status: dict[str, int]
    review_reasons: list[str]
    financial_approval: bool = False
    payment_action: bool = False

"""Foundation pipeline result models.

A verified foundation outcome is not financial approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from awre.extraction.evidence import ExecutionEvidence
from awre.ingestion.loader import IngestionResult
from awre.schemas.extraction import ExtractionResult
from awre.validation.models import VerificationReport


class FoundationOutcome(str, Enum):
    INGESTION_FAILED = "INGESTION_FAILED"
    PROVIDER_FAILED = "PROVIDER_FAILED"
    RESPONSE_VALIDATION_FAILED = "RESPONSE_VALIDATION_FAILED"
    EXTRACTION_INCOMPLETE = "EXTRACTION_INCOMPLETE"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    VERIFIED_WITHIN_SUPPORTED_SCOPE = "VERIFIED_WITHIN_SUPPORTED_SCOPE"


@dataclass(frozen=True)
class PipelineEvidence:
    """Non-sensitive execution evidence for one foundation run."""

    pipeline_run_id: str
    document_id: str | None
    content_sha256: str | None
    source_filename: str | None
    provider_name: str | None
    model: str | None
    mode: str | None
    mock_generated: bool | None
    extraction_execution_id: str | None
    verification_run_id: str | None
    outcome: FoundationOutcome
    error_category: str | None
    duration_ms: int
    token_usage_reported: bool
    financial_approval: bool = False
    payment_action: bool = False


@dataclass(frozen=True)
class PipelineResult:
    outcome: FoundationOutcome
    evidence: PipelineEvidence
    ingestion: IngestionResult | None
    extraction: ExtractionResult | None
    extraction_evidence: ExecutionEvidence | None
    verification: VerificationReport | None
    review_reasons: tuple[str, ...]

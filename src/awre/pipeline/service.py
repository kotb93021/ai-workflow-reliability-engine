"""Thin foundation orchestration.

Connects ingestion, extraction, schema validation, and semantic verification.
Business rules, human approval, and payment actions are out of scope.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from awre.extraction.provider import ExtractionProvider
from awre.extraction.service import ExtractionService
from awre.ingestion.errors import IngestionError
from awre.ingestion.loader import ingest_document
from awre.pipeline.models import FoundationOutcome, PipelineEvidence, PipelineResult
from awre.schemas.document import DocumentKind
from awre.schemas.status import ProcessingState
from awre.validation.models import DocumentVerificationOutcome
from awre.validation.service import VerificationService

_RESPONSE_VALIDATION_CATEGORIES = {"invalid_response", "refused_or_blocked"}


class FoundationPipeline:
    """Run the Day 001 foundation stages for one local document."""

    def __init__(
        self,
        provider: ExtractionProvider,
        *,
        verification: VerificationService | None = None,
    ) -> None:
        self._provider = provider
        self._extraction = ExtractionService(provider)
        self._verification = (
            VerificationService() if verification is None else verification
        )

    def run(
        self,
        path: str | Path,
        *,
        kind: DocumentKind,
    ) -> PipelineResult:
        started = time.perf_counter()
        pipeline_run_id = uuid.uuid4().hex
        filename = Path(path).name

        try:
            ingested = ingest_document(path, kind=kind)
        except IngestionError as exc:
            return self._result(
                started=started,
                pipeline_run_id=pipeline_run_id,
                outcome=FoundationOutcome.INGESTION_FAILED,
                filename=filename,
                error_category=exc.code,
                review_reasons=(exc.code,),
            )

        extraction = self._extraction.extract(ingested, kind=kind)
        if extraction.result.status.state is ProcessingState.FAILED:
            category = (
                extraction.result.status.error_code
                or extraction.evidence.error_category
            )
            outcome = (
                FoundationOutcome.RESPONSE_VALIDATION_FAILED
                if category in _RESPONSE_VALIDATION_CATEGORIES
                else FoundationOutcome.PROVIDER_FAILED
            )
            return self._result(
                started=started,
                pipeline_run_id=pipeline_run_id,
                outcome=outcome,
                filename=ingested.metadata.source_filename,
                ingested=ingested,
                extraction=extraction.result,
                extraction_evidence=extraction.evidence,
                error_category=category,
                review_reasons=(category or "extraction_failed",),
            )

        verification = self._verification.verify(
            ingested,
            extraction.result,
            extraction_execution_id=extraction.evidence.execution_id,
        )

        if extraction.result.status.state is ProcessingState.NEEDS_REVIEW:
            outcome = FoundationOutcome.EXTRACTION_INCOMPLETE
        elif verification.outcome is DocumentVerificationOutcome.VERIFICATION_FAILED:
            outcome = FoundationOutcome.VERIFICATION_FAILED
        elif verification.outcome is DocumentVerificationOutcome.REVIEW_REQUIRED:
            outcome = FoundationOutcome.REVIEW_REQUIRED
        elif (
            verification.outcome
            is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
        ):
            outcome = FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
        else:
            outcome = FoundationOutcome.REVIEW_REQUIRED

        reasons = tuple(verification.review_reasons)
        if (
            outcome is FoundationOutcome.EXTRACTION_INCOMPLETE
            and "EXTRACTION_INCOMPLETE" not in reasons
        ):
            reasons = reasons + ("EXTRACTION_INCOMPLETE",)

        return self._result(
            started=started,
            pipeline_run_id=pipeline_run_id,
            outcome=outcome,
            filename=ingested.metadata.source_filename,
            ingested=ingested,
            extraction=extraction.result,
            extraction_evidence=extraction.evidence,
            verification=verification,
            error_category=None,
            review_reasons=reasons,
        )

    def _result(
        self,
        *,
        started: float,
        pipeline_run_id: str,
        outcome: FoundationOutcome,
        filename: str | None,
        ingested=None,
        extraction=None,
        extraction_evidence=None,
        verification=None,
        error_category: str | None = None,
        review_reasons: tuple[str, ...] = (),
    ) -> PipelineResult:
        duration_ms = int((time.perf_counter() - started) * 1000)
        evidence = PipelineEvidence(
            pipeline_run_id=pipeline_run_id,
            document_id=None if ingested is None else ingested.metadata.document_id,
            content_sha256=None
            if ingested is None
            else ingested.metadata.content_sha256,
            source_filename=filename,
            provider_name=None
            if extraction_evidence is None
            else extraction_evidence.provider_name,
            model=None if extraction_evidence is None else extraction_evidence.model,
            mode=None if extraction_evidence is None else extraction_evidence.mode,
            mock_generated=None
            if extraction_evidence is None
            else extraction_evidence.mock_generated,
            extraction_execution_id=(
                None
                if extraction_evidence is None
                else extraction_evidence.execution_id
            ),
            verification_run_id=None
            if verification is None
            else verification.verification_run_id,
            outcome=outcome,
            error_category=error_category,
            duration_ms=duration_ms,
            token_usage_reported=(
                False
                if extraction_evidence is None
                else extraction_evidence.token_usage is not None
            ),
            financial_approval=False,
            payment_action=False,
        )
        return PipelineResult(
            outcome=outcome,
            evidence=evidence,
            ingestion=ingested,
            extraction=extraction,
            extraction_evidence=extraction_evidence,
            verification=verification,
            review_reasons=review_reasons,
        )

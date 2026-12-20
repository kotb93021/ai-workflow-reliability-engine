"""Persistent extraction provenance (REQ-064, REQ-065, ADR-024).

Provenance is copied from the execution evidence that actually ran. Missing historical
facts stay ``NOT_RECORDED``. Current server settings are never used to fill a gap.
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

NOT_RECORDED: Final = "NOT_RECORDED"

_FROZEN = ConfigDict(strict=True, extra="forbid", frozen=True)

RecordStatus = Literal["RECORDED", "NOT_RECORDED"]
SimulatedFlag = bool | Literal["NOT_RECORDED"]


class DocumentExecutionProvenance(BaseModel):
    """What is known about one document's extraction. No secrets, headers or source text."""

    model_config = _FROZEN

    record_status: RecordStatus
    document_id: str = Field(min_length=1)
    content_sha256: str = Field(min_length=1)
    extraction_execution_id: str = Field(min_length=1)
    provider_name: str = Field(min_length=1)
    execution_mode: str = Field(min_length=1)
    simulated: SimulatedFlag
    configured_model: str = Field(min_length=1)
    response_model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    token_usage_status: RecordStatus
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    extraction_outcome: str = Field(min_length=1)
    successful_live_execution: bool

    @classmethod
    def not_recorded(cls) -> DocumentExecutionProvenance:
        return cls(
            record_status="NOT_RECORDED",
            document_id=NOT_RECORDED,
            content_sha256=NOT_RECORDED,
            extraction_execution_id=NOT_RECORDED,
            provider_name=NOT_RECORDED,
            execution_mode=NOT_RECORDED,
            simulated=NOT_RECORDED,
            configured_model=NOT_RECORDED,
            response_model=NOT_RECORDED,
            prompt_version=NOT_RECORDED,
            token_usage_status="NOT_RECORDED",
            prompt_tokens=None,
            output_tokens=None,
            total_tokens=None,
            extraction_outcome=NOT_RECORDED,
            successful_live_execution=False,
        )


def _text(value: str | None) -> str:
    if value is None or value == "":
        return NOT_RECORDED
    return value


def provenance_from_pipeline(result: object) -> DocumentExecutionProvenance:
    """Build provenance from the pipeline result that actually ran.

    A failed or skipped extraction is recorded as such. It is never marked as a successful
    live execution. Fields the provider did not report stay ``NOT_RECORDED``.

    The pipeline object is read by attribute so this package does not import the extraction
    layer. Missing attributes are treated as absent evidence, never as a live success.
    """

    evidence = getattr(result, "extraction_evidence", None)
    pipeline = getattr(result, "evidence", None)
    if pipeline is None:
        return DocumentExecutionProvenance.not_recorded()
    if evidence is None:
        return DocumentExecutionProvenance(
            record_status="RECORDED",
            document_id=_text(pipeline.document_id),
            content_sha256=_text(pipeline.content_sha256),
            extraction_execution_id=NOT_RECORDED,
            provider_name=NOT_RECORDED,
            execution_mode=NOT_RECORDED,
            simulated=NOT_RECORDED,
            configured_model=NOT_RECORDED,
            response_model=NOT_RECORDED,
            prompt_version=NOT_RECORDED,
            token_usage_status="NOT_RECORDED",
            extraction_outcome=pipeline.outcome.value,
            successful_live_execution=False,
        )
    usage = evidence.token_usage
    live_success = (
        evidence.mode == "live"
        and evidence.mock_generated is False
        and evidence.outcome in {"succeeded", "needs_review"}
    )
    return DocumentExecutionProvenance(
        record_status="RECORDED",
        document_id=_text(evidence.document_id),
        content_sha256=_text(evidence.content_sha256),
        extraction_execution_id=_text(evidence.execution_id),
        provider_name=_text(evidence.provider_name),
        execution_mode=_text(evidence.mode),
        simulated=evidence.mock_generated,
        configured_model=_text(evidence.model),
        response_model=_text(evidence.response_model_version),
        prompt_version=_text(evidence.prompt_version),
        token_usage_status="RECORDED" if usage is not None else "NOT_RECORDED",
        prompt_tokens=None if usage is None else usage.prompt_tokens,
        output_tokens=None if usage is None else usage.output_tokens,
        total_tokens=None if usage is None else usage.total_tokens,
        extraction_outcome=evidence.outcome,
        successful_live_execution=live_success,
    )

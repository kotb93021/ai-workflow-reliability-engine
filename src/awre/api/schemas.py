"""Dedicated HTTP response and request schemas (REQ-038, REQ-043, REQ-045).

These are the public contract. Nested evidence reuses the validated domain report models so the
API cannot drift from what the engine recorded, but the top-level shapes, envelopes and field
names here are API-owned. ``financial_approval`` and ``payment_action`` are typed ``Literal[False]``.
"""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from awre.business import BusinessValidationReport
from awre.deduplication import DeduplicationReport, InvoiceRecord
from awre.reviews import ReviewDisposition, ReviewState
from awre.workflows.models import DocumentRef, ExceptionInfo, StageResult, WorkflowEvent
from awre.workflows.provenance import DocumentExecutionProvenance

T = TypeVar("T")

_OUT = ConfigDict(extra="forbid")


class PageInfo(BaseModel):
    model_config = _OUT
    limit: int
    offset: int
    total: int
    next_offset: int | None = Field(
        description="Offset of the next page, or null on the last page."
    )


class Envelope(BaseModel, Generic[T]):
    model_config = _OUT
    api_version: Literal["v1"] = "v1"
    data: T


class ListEnvelope(BaseModel, Generic[T]):
    model_config = _OUT
    api_version: Literal["v1"] = "v1"
    data: list[T]
    page: PageInfo


class ErrorBody(BaseModel):
    model_config = _OUT
    code: str = Field(description="Stable machine-readable error code.")
    message: str = Field(
        description="Fixed human-readable message. Never contains exception text or paths."
    )
    retryable: bool = Field(
        description="True only when retrying the same request may succeed."
    )
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    model_config = _OUT
    api_version: Literal["v1"] = "v1"
    error: ErrorBody
    workflow: dict[str, Any] | None = Field(
        default=None,
        description="Summary of the workflow result when a workflow ran but did not complete successfully.",
    )


# ------------------------------------------------------------------------------------ health


class HealthData(BaseModel):
    model_config = _OUT
    status: Literal["ok"]
    mode: Literal["offline", "gemini"]
    simulated: bool = Field(
        description="True when extraction is the labeled offline simulation, not a model."
    )
    provider: str
    schema_version: int
    live_provider_called: Literal[False] = Field(
        default=False, description="Health never calls an external provider."
    )


# ------------------------------------------------------------------------------------ reviews


class ReviewStateOut(BaseModel):
    model_config = _OUT
    review_item_id: str
    state: ReviewState
    version: int = Field(
        ge=1,
        description="Increases by 1 with every recorded decision. Send it back as expected_version.",
    )
    updated_at: str


class ReviewDecisionOut(BaseModel):
    model_config = _OUT
    decision_id: str
    review_item_id: str
    version: int
    disposition: ReviewDisposition
    previous_state: ReviewState
    new_state: ReviewState
    note: str | None
    decided_at: str
    actor: Literal["UNAUTHENTICATED_LOCAL_REQUEST"] = Field(
        description="The API has no authentication. No reviewer identity is claimed or stored."
    )
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False


class ReviewItemOut(BaseModel):
    """A review item as recorded by the workflow. Immutable evidence; only ``review`` changes."""

    model_config = _OUT
    review_item_id: str
    workflow_execution_id: str
    routing_outcome: str
    reason_codes: list[str]
    exception_category: str | None
    summary: str
    documents: list[DocumentRef]
    business_findings: list[dict[str, Any]]
    input_findings: list[dict[str, Any]]
    duplicate_classification: str | None
    duplicate_conflicts: list[dict[str, Any]]
    existing_record_id: str | None
    existing_document_id: str | None
    recommendation_only: Literal[True] = True
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False
    review: ReviewStateOut


class ReviewDetailOut(ReviewItemOut):
    decisions: list[ReviewDecisionOut]


class DecisionRequest(BaseModel):
    """Body of ``POST /api/v1/reviews/{review_item_id}/decision``. Unknown fields are rejected."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "disposition": "ACKNOWLEDGE",
                    "expected_version": 1,
                    "note": "Seen; checking the contract.",
                }
            ]
        },
    )

    disposition: ReviewDisposition = Field(
        description="ACKNOWLEDGE, REQUEST_CORRECTION or CLOSE_CASE."
    )
    expected_version: StrictInt = Field(
        ge=1,
        description="The review version the caller last saw. A stale version is rejected with 409.",
    )
    note: str | None = Field(
        default=None,
        description="Optional note, 1 to 500 characters, no control characters.",
        max_length=500,
    )


class DecisionResult(BaseModel):
    model_config = _OUT
    decision: ReviewDecisionOut
    review: ReviewStateOut
    notice: str = "Recording a decision is not a financial approval and triggers no payment or notification."


# ------------------------------------------------------------------------------------ workflows


class ReviewRef(BaseModel):
    model_config = _OUT
    review_item_id: str
    state: ReviewState | None
    version: int | None


class ExecutionReferences(BaseModel):
    model_config = _OUT
    pipeline_run_ids: dict[str, str]
    extraction_execution_ids: dict[str, str]
    verification_run_ids: dict[str, str]
    business_validation_run_id: str | None
    deduplication_execution_id: str | None


class ExecutionProvenanceOut(BaseModel):
    """Original extraction provenance. Distinct from the server's current mode."""

    model_config = _OUT
    contract: DocumentExecutionProvenance
    invoice: DocumentExecutionProvenance


class WorkflowSummary(BaseModel):
    model_config = _OUT
    workflow_execution_id: str
    outcome: str = Field(
        description="Routing outcome. HTTP 200 does not mean the invoice is correct."
    )
    final_state: str
    idempotency_key: str
    idempotency_outcome: str
    original_workflow_execution_id: str | None
    original_outcome: str | None
    reason_codes: list[str]
    exception_category: str | None
    retry_eligible: bool
    requires_intervention: bool
    contract: DocumentRef
    invoice: DocumentRef
    business_outcome: str | None
    deduplication_classification: str | None
    invoice_registered_by_this_execution: bool
    registered_record_id: str | None
    review: ReviewRef | None
    execution_references: ExecutionReferences
    execution_provenance: ExecutionProvenanceOut = Field(
        description=(
            "Provenance of the extraction that produced this stored result. "
            "NOT_RECORDED when the execution predates provenance storage. "
            "This is not the server's current mode."
        )
    )
    workflow_policy_version: str
    business_policy_version: str
    dedup_policy_version: str
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False


class SubmissionData(WorkflowSummary):
    provider_mode: Literal["offline", "gemini"] = Field(
        description="Current server extraction mode. Not historical execution provenance."
    )
    simulated: bool = Field(
        description="True when the current server mode is the labeled offline simulation, not a model."
    )
    submitted_filenames: dict[str, str] = Field(
        description="Sanitized display names of the uploaded files. They are not stored and never used as paths."
    )


class WorkflowDetail(WorkflowSummary):
    stage_results: list[StageResult]
    events: list[WorkflowEvent]
    exception: ExceptionInfo | None
    business_report: BusinessValidationReport | None
    deduplication_report: DeduplicationReport | None
    duration_ms: int


# ------------------------------------------------------------------------------------ invoices


class InvoiceOut(BaseModel):
    model_config = _OUT
    record_id: str
    document_id: str
    vendor_name: str
    invoice_id: str
    contract_reference: str
    currency: str
    total_amount: str = Field(description="Exact decimal as text. Never a float.")
    invoice_date: str
    registered_by_execution_id: str
    registered_with_idempotency_key: str
    verification_run_id: str


def invoice_out(record: InvoiceRecord) -> InvoiceOut:
    facts = record.facts
    return InvoiceOut(
        record_id=record.record_id,
        document_id=record.document_id,
        vendor_name=facts.vendor_name,
        invoice_id=facts.invoice_id,
        contract_reference=facts.contract_reference,
        currency=facts.currency,
        total_amount=format(facts.total_amount, "f"),
        invoice_date=facts.invoice_date,
        registered_by_execution_id=record.registered_by_execution_id,
        registered_with_idempotency_key=record.registered_with_idempotency_key,
        verification_run_id=record.verification_run_id,
    )


# ------------------------------------------------------------------------------------ metrics


class MetricsData(BaseModel):
    model_config = _OUT
    schema_version: int
    workflow_executions_total: int
    workflow_executions_by_outcome: dict[str, int]
    invoice_records_total: int
    review_items_total: int
    review_items_by_state: dict[str, int]
    review_decisions_total: int
    open_review_cases: int = Field(
        description="Review items whose state is not CLOSED."
    )
    definitions: dict[str, str]
    not_reported: list[str] = Field(
        description="Statistics that are deliberately absent because they are not persisted."
    )

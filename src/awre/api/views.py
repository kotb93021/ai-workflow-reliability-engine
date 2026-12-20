"""Conversion of validated domain objects into API schemas. Pure functions, no I/O."""

from __future__ import annotations

from typing import Any, TypedDict

from awre.api.schemas import (
    ExecutionProvenanceOut,
    ExecutionReferences,
    ReviewDecisionOut,
    ReviewDetailOut,
    ReviewItemOut,
    ReviewRef,
    ReviewStateOut,
    WorkflowDetail,
    WorkflowSummary,
)
from awre.persistence import StoredReview, StoredWorkflow
from awre.reviews import ReviewDecision, ReviewStatus
from awre.workflows.models import DocumentRef, WorkflowResult


class _SummaryFields(TypedDict):
    workflow_execution_id: str
    outcome: str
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
    execution_provenance: ExecutionProvenanceOut
    workflow_policy_version: str
    business_policy_version: str
    dedup_policy_version: str


class _ReviewFields(TypedDict):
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
    review: ReviewStateOut


def review_state_out(status: ReviewStatus) -> ReviewStateOut:
    return ReviewStateOut(
        review_item_id=status.review_item_id,
        state=status.state,
        version=status.version,
        updated_at=status.updated_at,
    )


def decision_out(decision: ReviewDecision) -> ReviewDecisionOut:
    return ReviewDecisionOut(
        decision_id=decision.decision_id,
        review_item_id=decision.review_item_id,
        version=decision.version,
        disposition=decision.disposition,
        previous_state=decision.previous_state,
        new_state=decision.new_state,
        note=decision.reviewer_note,
        decided_at=decision.decided_at,
        actor=decision.actor,
    )


def summary_fields(
    result: WorkflowResult, review: ReviewStatus | None
) -> _SummaryFields:
    report = result.deduplication_report
    review_ref = None
    if result.review_item_id is not None:
        review_ref = ReviewRef(
            review_item_id=result.review_item_id,
            state=None if review is None else review.state,
            version=None if review is None else review.version,
        )
    return {
        "workflow_execution_id": result.workflow_execution_id,
        "outcome": result.routing_outcome.value,
        "final_state": result.final_state.value,
        "idempotency_key": result.idempotency_key,
        "idempotency_outcome": result.idempotency_outcome.value,
        "original_workflow_execution_id": result.original_workflow_execution_id,
        "original_outcome": None
        if result.original_routing_outcome is None
        else result.original_routing_outcome.value,
        "reason_codes": list(result.reason_codes),
        "exception_category": None
        if result.exception is None
        else result.exception.category.value,
        "retry_eligible": result.retry_eligible,
        "requires_intervention": result.requires_intervention,
        "contract": result.contract,
        "invoice": result.invoice,
        "business_outcome": None
        if result.business_report is None
        else result.business_report.outcome.value,
        "deduplication_classification": None
        if report is None
        else report.classification.value,
        "invoice_registered_by_this_execution": result.invoice_registered_by_this_execution,
        "registered_record_id": None if report is None else report.registered_record_id,
        "review": review_ref,
        "execution_references": ExecutionReferences(
            pipeline_run_ids=dict(result.pipeline_run_ids),
            extraction_execution_ids=dict(result.extraction_execution_ids),
            verification_run_ids=dict(result.verification_run_ids),
            business_validation_run_id=result.business_validation_run_id,
            deduplication_execution_id=result.deduplication_execution_id,
        ),
        "execution_provenance": ExecutionProvenanceOut(
            contract=result.contract_provenance,
            invoice=result.invoice_provenance,
        ),
        "workflow_policy_version": result.workflow_policy_version,
        "business_policy_version": result.business_policy_version,
        "dedup_policy_version": result.dedup_policy_version,
    }


def workflow_summary(
    result: WorkflowResult, review: ReviewStatus | None
) -> WorkflowSummary:
    return WorkflowSummary(**summary_fields(result, review))


def workflow_detail(stored: StoredWorkflow) -> WorkflowDetail:
    result = stored.result
    return WorkflowDetail(
        **summary_fields(result, stored.review),
        stage_results=list(result.stage_results),
        events=list(result.events),
        exception=result.exception,
        business_report=result.business_report,
        deduplication_report=result.deduplication_report,
        duration_ms=result.duration_ms,
    )


def review_item_out(stored: StoredReview) -> ReviewItemOut:
    return ReviewItemOut(**_review_fields(stored))


def review_detail_out(
    stored: StoredReview, decisions: tuple[ReviewDecision, ...]
) -> ReviewDetailOut:
    return ReviewDetailOut(
        **_review_fields(stored), decisions=[decision_out(item) for item in decisions]
    )


def _review_fields(stored: StoredReview) -> _ReviewFields:
    item = stored.item
    return {
        "review_item_id": item.review_item_id,
        "workflow_execution_id": item.workflow_execution_id,
        "routing_outcome": item.routing_outcome.value,
        "reason_codes": list(item.reason_codes),
        "exception_category": None
        if item.exception_category is None
        else item.exception_category.value,
        "summary": item.summary,
        "documents": list(item.documents),
        "business_findings": [
            finding.model_dump(mode="json") for finding in item.business_findings
        ],
        "input_findings": [
            finding.model_dump(mode="json") for finding in item.input_findings
        ],
        "duplicate_classification": (
            None
            if item.duplicate_classification is None
            else item.duplicate_classification.value
        ),
        "duplicate_conflicts": [
            conflict.model_dump(mode="json") for conflict in item.duplicate_conflicts
        ],
        "existing_record_id": item.existing_record_id,
        "existing_document_id": item.existing_document_id,
        "review": review_state_out(stored.status),
    }

"""Workflow result, evidence, and review item models (REQ-022 to REQ-025).

A review item is a recommendation for a person to look at a case. It is never an
approval. ``financial_approval`` and ``payment_action`` are typed ``Literal[False]``
on every model that could be mistaken for a decision.

``WorkflowResult`` rejects inconsistent combinations at construction, so a
routing defect that would report a success outcome without the evidence for it
cannot silently produce a result.
"""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.business import (
    BusinessOutcome,
    BusinessRuleResult,
    BusinessValidationReport,
    DocumentRole,
    EvidenceReference,
    InputFinding,
)
from awre.deduplication import (
    DeduplicationReport,
    DuplicateClassification,
    FieldConflict,
)
from awre.schemas.types import NonEmptyStr, Sha256Hex
from awre.workflows.decisions import ExceptionCategory
from awre.workflows.provenance import DocumentExecutionProvenance
from awre.workflows.states import (
    REVIEW_ITEM_OUTCOMES,
    STORED_TERMINAL_OUTCOMES,
    RoutingOutcome,
    StageStatus,
    WorkflowStage,
    WorkflowState,
)

WORKFLOW_REQUEST_SCHEMA = "awre-workflow-request-v1"


def workflow_request_fingerprint(
    *,
    contract_sha256: str,
    invoice_sha256: str,
    business_policy_version: str,
    dedup_policy_version: str,
    workflow_policy_version: str,
) -> str:
    """Canonical SHA-256 of the complete workflow request.

    The two documents are separate, named components, so swapping contract and
    invoice changes the fingerprint. Only ingested content hashes and policy
    versions are used: never AI claims, filenames, or paths.
    """

    canonical = json.dumps(
        {
            "schema": WORKFLOW_REQUEST_SCHEMA,
            "contract_sha256": contract_sha256,
            "invoice_sha256": invoice_sha256,
            "business_policy_version": business_policy_version,
            "dedup_policy_version": dedup_policy_version,
            "workflow_policy_version": workflow_policy_version,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def derive_invoice_key(workflow_key: str) -> str:
    """Deterministic invoice-level idempotency key derived from a workflow key.

    It lets a retry of the same workflow key reach the same invoice-level result by
    replay, so a failure after registration cannot register the invoice twice. It
    stays within the invoice-level key alphabet and length.
    """

    return "wf-" + hashlib.sha256(workflow_key.encode("utf-8")).hexdigest()


class WorkflowIdempotencyOutcome(str, Enum):
    FIRST_EXECUTION = "FIRST_EXECUTION"
    REPLAYED = "REPLAYED"
    KEY_CONFLICT = "KEY_CONFLICT"
    NOT_RECORDED = "NOT_RECORDED"


_FROZEN = ConfigDict(strict=True, extra="forbid", frozen=True)


class DocumentRef(BaseModel):
    """Identity of one input document. Never contains document text."""

    model_config = _FROZEN

    role: DocumentRole
    document_id: NonEmptyStr | None = None
    content_sha256: Sha256Hex | None = None
    source_filename: NonEmptyStr | None = None


class StageResult(BaseModel):
    """Outcome of one stage for one subject (contract, invoice, or the whole case)."""

    model_config = _FROZEN

    stage: WorkflowStage
    subject: DocumentRole | None = None
    status: StageStatus
    reason_codes: tuple[NonEmptyStr, ...] = ()
    reference: NonEmptyStr | None = None


class WorkflowEvent(BaseModel):
    """One ordered fact about an executed stage. Unexecuted stages emit no event."""

    model_config = _FROZEN

    sequence: int = Field(ge=1)
    workflow_execution_id: NonEmptyStr
    stage: WorkflowStage
    subject: DocumentRole | None = None
    previous_state: WorkflowState
    next_state: WorkflowState
    outcome: NonEmptyStr
    reason_codes: tuple[NonEmptyStr, ...] = ()
    related_execution_id: NonEmptyStr | None = None
    elapsed_ms: int = Field(ge=0)

    @property
    def transitioned(self) -> bool:
        return self.previous_state is not self.next_state


class ExceptionInfo(BaseModel):
    """Structured exception category with an explicit retry disposition."""

    model_config = _FROZEN

    category: ExceptionCategory
    source_stage: WorkflowStage
    subject: DocumentRole | None = None
    reason_code: NonEmptyStr
    retryable: bool
    requires_intervention: bool


class ReviewItem(BaseModel):
    """In-memory recommendation for a person to review a case. Not an approval."""

    model_config = _FROZEN

    review_item_id: NonEmptyStr
    workflow_execution_id: NonEmptyStr
    routing_outcome: RoutingOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    exception_category: ExceptionCategory | None = None
    summary: NonEmptyStr
    documents: tuple[DocumentRef, ...]
    verification_run_ids: dict[str, str] = Field(default_factory=dict)
    verification_evidence: tuple[EvidenceReference, ...] = ()
    input_findings: tuple[InputFinding, ...] = ()
    business_findings: tuple[BusinessRuleResult, ...] = ()
    duplicate_classification: DuplicateClassification | None = None
    duplicate_conflicts: tuple[FieldConflict, ...] = ()
    existing_record_id: NonEmptyStr | None = None
    existing_document_id: NonEmptyStr | None = None
    recommendation_only: Literal[True] = True
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False

    @model_validator(mode="after")
    def validate_review_item(self) -> ReviewItem:
        if self.routing_outcome not in REVIEW_ITEM_OUTCOMES:
            raise ValueError(
                "a review item exists only for outcomes that need a person"
            )
        return self


class WorkflowResult(BaseModel):
    """Structured, in-memory result of one workflow execution."""

    model_config = _FROZEN

    workflow_execution_id: NonEmptyStr
    workflow_policy_version: NonEmptyStr
    business_policy_version: NonEmptyStr
    dedup_policy_version: NonEmptyStr
    idempotency_key: NonEmptyStr
    request_fingerprint: Sha256Hex | None = None
    idempotency_outcome: WorkflowIdempotencyOutcome
    original_workflow_execution_id: NonEmptyStr | None = None
    original_routing_outcome: RoutingOutcome | None = None

    contract: DocumentRef
    invoice: DocumentRef
    pipeline_run_ids: dict[str, str] = Field(default_factory=dict)
    extraction_execution_ids: dict[str, str] = Field(default_factory=dict)
    verification_run_ids: dict[str, str] = Field(default_factory=dict)
    business_validation_run_id: NonEmptyStr | None = None
    deduplication_execution_id: NonEmptyStr | None = None

    stage_results: tuple[StageResult, ...]
    events: tuple[WorkflowEvent, ...] = Field(min_length=1)
    final_state: WorkflowState
    routing_outcome: RoutingOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    exception: ExceptionInfo | None = None
    retry_eligible: bool
    requires_intervention: bool
    duration_ms: int = Field(ge=0)

    review_item_id: NonEmptyStr | None = None
    review_item_created: bool = False

    business_report: BusinessValidationReport | None = None
    deduplication_report: DeduplicationReport | None = None

    contract_provenance: DocumentExecutionProvenance = Field(
        default_factory=DocumentExecutionProvenance.not_recorded
    )
    invoice_provenance: DocumentExecutionProvenance = Field(
        default_factory=DocumentExecutionProvenance.not_recorded
    )

    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False

    @property
    def invoice_registered_by_this_execution(self) -> bool:
        """True only if this execution itself created the invoice record.

        A replay carries the original execution's deduplication report as evidence. That
        report belongs to the original execution, so a replay never counts as registering.
        """

        report = self.deduplication_report
        return (
            report is not None
            and report.registered
            and self.idempotency_outcome is not WorkflowIdempotencyOutcome.REPLAYED
        )

    @model_validator(mode="after")
    def validate_consistency(self) -> WorkflowResult:
        outcome = self.routing_outcome
        business = (
            None if self.business_report is None else self.business_report.outcome
        )
        dedup = (
            None
            if self.deduplication_report is None
            else self.deduplication_report.classification
        )
        registered = self.invoice_registered_by_this_execution

        if self.final_state is not WorkflowState.ROUTED:
            raise ValueError("a workflow result is always in the ROUTED state")
        last = self.events[-1]
        if (
            last.stage is not WorkflowStage.ROUTING
            or last.next_state is not WorkflowState.ROUTED
        ):
            raise ValueError("the last event must be the routing event into ROUTED")
        if [event.sequence for event in self.events] != list(
            range(1, len(self.events) + 1)
        ):
            raise ValueError("event sequence numbers must be consecutive from 1")

        if outcome is RoutingOutcome.READY_FOR_HUMAN_REVIEW:
            if business is not BusinessOutcome.BUSINESS_RULES_PASSED or (
                dedup is not DuplicateClassification.NEW_INVOICE
            ):
                raise ValueError(
                    "READY_FOR_HUMAN_REVIEW requires passed business rules and a NEW_INVOICE classification"
                )
        elif outcome is RoutingOutcome.BUSINESS_EXCEPTION:
            if business is not BusinessOutcome.BUSINESS_EXCEPTION or (
                dedup is not DuplicateClassification.NEW_INVOICE
            ):
                raise ValueError(
                    "BUSINESS_EXCEPTION requires a business exception and a NEW_INVOICE"
                )
        elif outcome is RoutingOutcome.DUPLICATE_BLOCKED:
            if dedup not in {
                DuplicateClassification.EXACT_FILE_DUPLICATE,
                DuplicateClassification.BUSINESS_DUPLICATE,
            }:
                raise ValueError(
                    "DUPLICATE_BLOCKED requires an exact-file or business duplicate"
                )
            if registered:
                raise ValueError("a blocked duplicate cannot create an invoice record")
        elif outcome is RoutingOutcome.DUPLICATE_CONFLICT:
            if dedup is not DuplicateClassification.CONFLICTING_DUPLICATE:
                raise ValueError(
                    "DUPLICATE_CONFLICT requires a conflicting duplicate classification"
                )
            if registered:
                raise ValueError(
                    "a conflicting duplicate cannot create an invoice record"
                )
        elif outcome is RoutingOutcome.SOURCE_VERIFICATION_REQUIRED:
            blocked_by_gate = self.deduplication_report is None and business in {
                BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
            }
            if not (
                blocked_by_gate
                or dedup is DuplicateClassification.VERIFICATION_REQUIRED
            ):
                raise ValueError(
                    "SOURCE_VERIFICATION_REQUIRED requires a blocked business gate or a "
                    "deduplication VERIFICATION_REQUIRED"
                )
            if registered:
                raise ValueError("an unverified invoice cannot be registered")
        elif outcome is RoutingOutcome.IDEMPOTENCY_CONFLICT:
            if registered:
                raise ValueError(
                    "an idempotency conflict cannot create an invoice record"
                )
            if self.idempotency_outcome is not WorkflowIdempotencyOutcome.KEY_CONFLICT:
                raise ValueError(
                    "IDEMPOTENCY_CONFLICT requires the KEY_CONFLICT idempotency outcome"
                )
        elif outcome is RoutingOutcome.IDEMPOTENT_REPLAY:
            if (
                self.idempotency_outcome is not WorkflowIdempotencyOutcome.REPLAYED
                or self.original_workflow_execution_id is None
                or self.original_routing_outcome not in STORED_TERMINAL_OUTCOMES
            ):
                raise ValueError(
                    "a replay must reference the original stored execution and outcome"
                )
            if registered or self.review_item_created:
                raise ValueError(
                    "a replay cannot create an invoice record or a review item"
                )

        if self.retry_eligible != (outcome is RoutingOutcome.RETRYABLE_FAILURE):
            raise ValueError("retry eligibility is true exactly for RETRYABLE_FAILURE")

        stored = outcome in STORED_TERMINAL_OUTCOMES
        if stored != (
            self.idempotency_outcome is WorkflowIdempotencyOutcome.FIRST_EXECUTION
        ):
            raise ValueError(
                "FIRST_EXECUTION is the idempotency outcome of stored terminal results only"
            )
        if (
            stored or outcome is RoutingOutcome.IDEMPOTENT_REPLAY
        ) and self.request_fingerprint is None:
            raise ValueError(
                "stored and replayed results require a request fingerprint"
            )

        needs_review_item = outcome in REVIEW_ITEM_OUTCOMES
        if needs_review_item != (
            self.review_item_created and self.review_item_id is not None
        ):
            raise ValueError(
                "a review item is created exactly for outcomes that need a person"
            )
        if not needs_review_item and outcome is not RoutingOutcome.IDEMPOTENT_REPLAY:
            if self.review_item_id is not None:
                raise ValueError("this outcome must not reference a review item")

        exception_required = outcome not in {
            RoutingOutcome.READY_FOR_HUMAN_REVIEW,
            RoutingOutcome.IDEMPOTENT_REPLAY,
        }
        if exception_required and self.exception is None:
            raise ValueError("this outcome requires a structured exception")
        if not exception_required and self.exception is not None:
            raise ValueError("this outcome carries no exception")
        return self

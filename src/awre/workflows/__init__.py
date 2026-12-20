"""Workflow orchestration and exception routing (Day 002 Task 003).

A deterministic orchestration layer over the existing foundation pipeline,
business validation, and deduplication. The in-memory registry and ledger are the
default. Durable storage and the atomic finalization boundary live in
``awre.persistence`` (Day 003 Task 001); this package contains no storage code. No
web framework, no n8n, no autonomous agents. A review item is a recommendation and
never an approval.
"""

from awre.workflows.decisions import (
    DEFAULT_WORKFLOW_POLICY,
    DISPOSITIONS,
    WORKFLOW_POLICY_VERSION,
    ExceptionCategory,
    RetryDisposition,
    WorkflowPolicy,
    category_for_provider_failure,
    disposition_for,
)
from awre.workflows.finalization import (
    CommitOutcomeUncertainError,
    FinalizationBoundary,
    FinalizationError,
    FinalizationTransaction,
    TransactionNotStartedError,
    TransactionRolledBackError,
)
from awre.workflows.ledger import (
    CommitOutcome,
    InMemoryWorkflowLedger,
    LedgerEntry,
    LedgerError,
    WorkflowLedger,
)
from awre.workflows.models import (
    WORKFLOW_REQUEST_SCHEMA,
    DocumentRef,
    ExceptionInfo,
    ReviewItem,
    StageResult,
    WorkflowEvent,
    WorkflowIdempotencyOutcome,
    WorkflowResult,
    derive_invoice_key,
    workflow_request_fingerprint,
)
from awre.workflows.provenance import (
    NOT_RECORDED,
    DocumentExecutionProvenance,
    provenance_from_pipeline,
)
from awre.workflows.routing import (
    DocumentFailure,
    RoutingDecision,
    RoutingInputs,
    decide,
    may_continue_to_deduplication,
)
from awre.workflows.service import WorkflowService
from awre.workflows.states import (
    ALLOWED_TRANSITIONS,
    REVIEW_ITEM_OUTCOMES,
    STORED_TERMINAL_OUTCOMES,
    InvalidTransitionError,
    RoutingOutcome,
    StageStatus,
    StateMachine,
    WorkflowStage,
    WorkflowState,
    assert_transition,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "DEFAULT_WORKFLOW_POLICY",
    "DISPOSITIONS",
    "REVIEW_ITEM_OUTCOMES",
    "STORED_TERMINAL_OUTCOMES",
    "WORKFLOW_POLICY_VERSION",
    "WORKFLOW_REQUEST_SCHEMA",
    "CommitOutcome",
    "CommitOutcomeUncertainError",
    "DocumentFailure",
    "DocumentRef",
    "ExceptionCategory",
    "ExceptionInfo",
    "FinalizationBoundary",
    "FinalizationError",
    "FinalizationTransaction",
    "DocumentExecutionProvenance",
    "InMemoryWorkflowLedger",
    "InvalidTransitionError",
    "LedgerEntry",
    "LedgerError",
    "NOT_RECORDED",
    "RetryDisposition",
    "ReviewItem",
    "RoutingDecision",
    "RoutingInputs",
    "RoutingOutcome",
    "StageResult",
    "StageStatus",
    "StateMachine",
    "TransactionNotStartedError",
    "TransactionRolledBackError",
    "WorkflowEvent",
    "WorkflowIdempotencyOutcome",
    "WorkflowLedger",
    "WorkflowPolicy",
    "WorkflowResult",
    "WorkflowService",
    "WorkflowStage",
    "WorkflowState",
    "assert_transition",
    "category_for_provider_failure",
    "decide",
    "derive_invoice_key",
    "disposition_for",
    "may_continue_to_deduplication",
    "provenance_from_pipeline",
    "workflow_request_fingerprint",
]

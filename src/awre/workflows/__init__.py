"""Workflow orchestration and exception routing (Day 002 Task 003).

A deterministic orchestration layer over the existing foundation pipeline,
business validation, and deduplication. In-memory only: no persistence, no web
framework, no n8n, no autonomous agents. A review item is a recommendation and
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
    "DocumentFailure",
    "DocumentRef",
    "ExceptionCategory",
    "ExceptionInfo",
    "InMemoryWorkflowLedger",
    "InvalidTransitionError",
    "LedgerEntry",
    "LedgerError",
    "RetryDisposition",
    "ReviewItem",
    "RoutingDecision",
    "RoutingInputs",
    "RoutingOutcome",
    "StageResult",
    "StageStatus",
    "StateMachine",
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
    "workflow_request_fingerprint",
]

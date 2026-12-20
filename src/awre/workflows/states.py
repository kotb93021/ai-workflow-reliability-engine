"""Workflow states, stage statuses, routing outcomes, and the transition table (REQ-022).

A state means that stage executed to completion. A stage that completed with an
exception still advances the state. A stage that failed or was blocked does not
advance it. ``ROUTED`` is terminal. The transition table below is the single
definition of permitted transitions, and ``assert_transition`` rejects every
other transition explicitly.
"""

from __future__ import annotations

from enum import Enum


class WorkflowState(str, Enum):
    RECEIVED = "RECEIVED"
    INGESTION_COMPLETED = "INGESTION_COMPLETED"
    EXTRACTION_COMPLETED = "EXTRACTION_COMPLETED"
    SOURCE_VERIFICATION_COMPLETED = "SOURCE_VERIFICATION_COMPLETED"
    BUSINESS_VALIDATION_COMPLETED = "BUSINESS_VALIDATION_COMPLETED"
    DEDUPLICATION_COMPLETED = "DEDUPLICATION_COMPLETED"
    ROUTED = "ROUTED"


class WorkflowStage(str, Enum):
    INGESTION = "INGESTION"
    EXTRACTION = "EXTRACTION"
    SOURCE_VERIFICATION = "SOURCE_VERIFICATION"
    BUSINESS_VALIDATION = "BUSINESS_VALIDATION"
    DEDUPLICATION = "DEDUPLICATION"
    ROUTING = "ROUTING"


class StageStatus(str, Enum):
    """Outcome of one stage for one subject.

    ``SKIPPED``: not invoked because an earlier outcome made it inapplicable.
    ``BLOCKED``: invoked, but it could not evaluate its input.
    ``REPLAYED``: the result is the stored result of an earlier execution.
    """

    COMPLETED = "COMPLETED"
    COMPLETED_WITH_EXCEPTION = "COMPLETED_WITH_EXCEPTION"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"
    REPLAYED = "REPLAYED"


#: Stage statuses after which the workflow state may advance.
ADVANCING_STATUSES = frozenset(
    {StageStatus.COMPLETED, StageStatus.COMPLETED_WITH_EXCEPTION, StageStatus.REPLAYED}
)

#: The state reached when each stage completes.
STATE_AFTER_STAGE: dict[WorkflowStage, WorkflowState] = {
    WorkflowStage.INGESTION: WorkflowState.INGESTION_COMPLETED,
    WorkflowStage.EXTRACTION: WorkflowState.EXTRACTION_COMPLETED,
    WorkflowStage.SOURCE_VERIFICATION: WorkflowState.SOURCE_VERIFICATION_COMPLETED,
    WorkflowStage.BUSINESS_VALIDATION: WorkflowState.BUSINESS_VALIDATION_COMPLETED,
    WorkflowStage.DEDUPLICATION: WorkflowState.DEDUPLICATION_COMPLETED,
    WorkflowStage.ROUTING: WorkflowState.ROUTED,
}


class RoutingOutcome(str, Enum):
    READY_FOR_HUMAN_REVIEW = "READY_FOR_HUMAN_REVIEW"
    SOURCE_VERIFICATION_REQUIRED = "SOURCE_VERIFICATION_REQUIRED"
    BUSINESS_EXCEPTION = "BUSINESS_EXCEPTION"
    DUPLICATE_BLOCKED = "DUPLICATE_BLOCKED"
    DUPLICATE_CONFLICT = "DUPLICATE_CONFLICT"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    IDEMPOTENT_REPLAY = "IDEMPOTENT_REPLAY"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    PROCESSING_FAILED = "PROCESSING_FAILED"


#: Outcomes whose result is stored under the workflow key and replayed.
STORED_TERMINAL_OUTCOMES = frozenset(
    {
        RoutingOutcome.READY_FOR_HUMAN_REVIEW,
        RoutingOutcome.SOURCE_VERIFICATION_REQUIRED,
        RoutingOutcome.BUSINESS_EXCEPTION,
        RoutingOutcome.DUPLICATE_BLOCKED,
        RoutingOutcome.DUPLICATE_CONFLICT,
    }
)

#: Outcomes for which a review item is created (a recommendation, never an approval).
REVIEW_ITEM_OUTCOMES = frozenset(
    {
        RoutingOutcome.READY_FOR_HUMAN_REVIEW,
        RoutingOutcome.SOURCE_VERIFICATION_REQUIRED,
        RoutingOutcome.BUSINESS_EXCEPTION,
        RoutingOutcome.DUPLICATE_CONFLICT,
    }
)

_ORDER = (
    WorkflowState.RECEIVED,
    WorkflowState.INGESTION_COMPLETED,
    WorkflowState.EXTRACTION_COMPLETED,
    WorkflowState.SOURCE_VERIFICATION_COMPLETED,
    WorkflowState.BUSINESS_VALIDATION_COMPLETED,
    WorkflowState.DEDUPLICATION_COMPLETED,
    WorkflowState.ROUTED,
)

#: Exact transition table. Each state may advance to the next state or go directly to ROUTED.
ALLOWED_TRANSITIONS: dict[WorkflowState, frozenset[WorkflowState]] = {
    WorkflowState.RECEIVED: frozenset(
        {WorkflowState.INGESTION_COMPLETED, WorkflowState.ROUTED}
    ),
    WorkflowState.INGESTION_COMPLETED: frozenset(
        {WorkflowState.EXTRACTION_COMPLETED, WorkflowState.ROUTED}
    ),
    WorkflowState.EXTRACTION_COMPLETED: frozenset(
        {WorkflowState.SOURCE_VERIFICATION_COMPLETED, WorkflowState.ROUTED}
    ),
    WorkflowState.SOURCE_VERIFICATION_COMPLETED: frozenset(
        {WorkflowState.BUSINESS_VALIDATION_COMPLETED, WorkflowState.ROUTED}
    ),
    WorkflowState.BUSINESS_VALIDATION_COMPLETED: frozenset(
        {WorkflowState.DEDUPLICATION_COMPLETED, WorkflowState.ROUTED}
    ),
    WorkflowState.DEDUPLICATION_COMPLETED: frozenset({WorkflowState.ROUTED}),
    WorkflowState.ROUTED: frozenset(),
}

assert set(ALLOWED_TRANSITIONS) == set(_ORDER)  # the table covers every state


class InvalidTransitionError(Exception):
    """Raised for a transition that the table does not permit."""

    def __init__(self, previous: WorkflowState, requested: WorkflowState) -> None:
        self.previous = previous
        self.requested = requested
        super().__init__(
            f"transition {previous.value} -> {requested.value} is not permitted"
        )


def assert_transition(previous: WorkflowState, requested: WorkflowState) -> None:
    """Raise ``InvalidTransitionError`` unless the transition is in the table."""

    if requested not in ALLOWED_TRANSITIONS[previous]:
        raise InvalidTransitionError(previous, requested)


class StateMachine:
    """Tracks the current state and validates every transition against the table."""

    def __init__(self) -> None:
        self._state = WorkflowState.RECEIVED

    @property
    def state(self) -> WorkflowState:
        return self._state

    @property
    def is_terminal(self) -> bool:
        return not ALLOWED_TRANSITIONS[self._state]

    def transition(self, requested: WorkflowState) -> WorkflowState:
        assert_transition(self._state, requested)
        self._state = requested
        return self._state

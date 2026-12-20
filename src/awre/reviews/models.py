"""Review states, dispositions and the transition table (REQ-045, ADR-020).

A review item is a recommendation for a person to look at a case. The review *state* says
where that case stands in a person's handling of it. It is bookkeeping about the review
case, never a business decision: no state and no disposition approves an invoice, accepts a
transaction or authorizes a payment, and no model here can carry such a flag as true.

The original workflow result, its evidence and the review item itself are never changed by
a decision. A decision is an appended event, and the current state is a separate row.

This module imports no storage and no web framework.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from awre.schemas.types import NonEmptyStr

MAX_NOTE_CHARS = 500

#: No identity provider exists. A decision is recorded as coming from an unauthenticated local
#: request, and nothing in the system treats it as a verified person.
UNAUTHENTICATED_ACTOR: Literal["UNAUTHENTICATED_LOCAL_REQUEST"] = (
    "UNAUTHENTICATED_LOCAL_REQUEST"
)

INITIAL_VERSION = 1


class ReviewState(str, Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CORRECTION_REQUESTED = "CORRECTION_REQUESTED"
    CLOSED = "CLOSED"


class ReviewDisposition(str, Enum):
    """What the reviewer asks for. The target state comes from the transition table."""

    ACKNOWLEDGE = "ACKNOWLEDGE"
    REQUEST_CORRECTION = "REQUEST_CORRECTION"
    CLOSE_CASE = "CLOSE_CASE"


#: The single definition of permitted transitions. Anything not listed is refused.
TRANSITIONS: dict[tuple[ReviewState, ReviewDisposition], ReviewState] = {
    (ReviewState.OPEN, ReviewDisposition.ACKNOWLEDGE): ReviewState.ACKNOWLEDGED,
    (
        ReviewState.OPEN,
        ReviewDisposition.REQUEST_CORRECTION,
    ): ReviewState.CORRECTION_REQUESTED,
    (ReviewState.OPEN, ReviewDisposition.CLOSE_CASE): ReviewState.CLOSED,
    (
        ReviewState.ACKNOWLEDGED,
        ReviewDisposition.REQUEST_CORRECTION,
    ): ReviewState.CORRECTION_REQUESTED,
    (ReviewState.ACKNOWLEDGED, ReviewDisposition.CLOSE_CASE): ReviewState.CLOSED,
    (
        ReviewState.CORRECTION_REQUESTED,
        ReviewDisposition.ACKNOWLEDGE,
    ): ReviewState.ACKNOWLEDGED,
    (
        ReviewState.CORRECTION_REQUESTED,
        ReviewDisposition.CLOSE_CASE,
    ): ReviewState.CLOSED,
}


class ReviewError(Exception):
    """Base class for review-management failures."""


class ReviewNotFoundError(ReviewError):
    """No review item has this identity."""


class StaleReviewVersionError(ReviewError):
    """The caller decided on an out-of-date view of the review."""

    def __init__(
        self, expected: int, current_version: int, current_state: ReviewState
    ) -> None:
        self.expected = expected
        self.current_version = current_version
        self.current_state = current_state
        super().__init__("the review changed since the expected version was read")


class InvalidReviewTransitionError(ReviewError):
    """The disposition is not allowed from the current state."""

    def __init__(self, state: ReviewState, disposition: ReviewDisposition) -> None:
        self.state = state
        self.disposition = disposition
        super().__init__(f"{disposition.value} is not allowed from {state.value}")


class InvalidReviewNoteError(ReviewError):
    """The reviewer note is not acceptable. It is never trimmed, truncated or repaired."""


class ReviewStoreBusyError(ReviewError):
    """The database stayed locked longer than the busy timeout. Nothing was recorded."""


class ReviewStorageError(ReviewError):
    """A storage failure. Nothing was recorded (the decision transaction was rolled back)."""


class ReviewStatus(BaseModel):
    """The current review state of one review item."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    review_item_id: NonEmptyStr
    state: ReviewState
    version: int = Field(ge=INITIAL_VERSION)
    updated_at: NonEmptyStr


class ReviewDecision(BaseModel):
    """One appended decision event. Immutable once recorded."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    decision_id: NonEmptyStr
    review_item_id: NonEmptyStr
    version: int = Field(ge=INITIAL_VERSION + 1)
    disposition: ReviewDisposition
    previous_state: ReviewState
    new_state: ReviewState
    reviewer_note: NonEmptyStr | None = None
    decided_at: NonEmptyStr
    actor: Literal["UNAUTHENTICATED_LOCAL_REQUEST"] = UNAUTHENTICATED_ACTOR
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False


@dataclass(frozen=True)
class DecisionPlan:
    new_state: ReviewState
    new_version: int


def validate_note(note: object) -> str | None:
    """Return the note unchanged, or None when there is none. Raise for an unacceptable note."""

    if note is None:
        return None
    if not isinstance(note, str):
        raise InvalidReviewNoteError("the reviewer note must be text")
    if note.strip() == "":
        raise InvalidReviewNoteError(
            "the reviewer note must not be blank; omit it instead"
        )
    if len(note) > MAX_NOTE_CHARS:
        raise InvalidReviewNoteError(
            f"the reviewer note is limited to {MAX_NOTE_CHARS} characters"
        )
    for character in note:
        if (ord(character) < 32 and character not in "\n\t") or ord(character) == 127:
            raise InvalidReviewNoteError(
                "the reviewer note contains a control character"
            )
    return note


def plan_decision(
    state: ReviewState,
    version: int,
    disposition: ReviewDisposition,
    expected_version: int,
) -> DecisionPlan:
    """Decide what a disposition does, or raise. Pure: no storage, no clock.

    A stale expected version is reported before an invalid transition, because it means the
    caller is looking at an out-of-date review and its other assumptions cannot be trusted.
    """

    if expected_version != version:
        raise StaleReviewVersionError(expected_version, version, state)
    target = TRANSITIONS.get((state, disposition))
    if target is None:
        raise InvalidReviewTransitionError(state, disposition)
    return DecisionPlan(new_state=target, new_version=version + 1)


def format_timestamp(moment: datetime) -> str:
    """UTC timestamp text with millisecond precision, e.g. ``2026-12-20T12:00:00.123+00:00``."""

    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return moment.astimezone(tz=timezone.utc).isoformat(timespec="milliseconds")


__all__ = [
    "INITIAL_VERSION",
    "MAX_NOTE_CHARS",
    "TRANSITIONS",
    "UNAUTHENTICATED_ACTOR",
    "DecisionPlan",
    "InvalidReviewNoteError",
    "InvalidReviewTransitionError",
    "ReviewDecision",
    "ReviewDisposition",
    "ReviewError",
    "ReviewNotFoundError",
    "ReviewState",
    "ReviewStatus",
    "ReviewStorageError",
    "ReviewStoreBusyError",
    "StaleReviewVersionError",
    "format_timestamp",
    "plan_decision",
    "validate_note",
]

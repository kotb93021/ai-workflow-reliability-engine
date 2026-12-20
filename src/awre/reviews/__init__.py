"""Human review management: states, transitions and decision events (Day 003 Task 002).

Pure domain logic with no storage and no web framework. Storage is in ``awre.persistence``.
A review decision is bookkeeping about a review case. It is never an approval of an invoice or
a payment.
"""

from awre.reviews.models import (
    INITIAL_VERSION,
    MAX_NOTE_CHARS,
    TRANSITIONS,
    UNAUTHENTICATED_ACTOR,
    DecisionPlan,
    InvalidReviewNoteError,
    InvalidReviewTransitionError,
    ReviewDecision,
    ReviewDisposition,
    ReviewError,
    ReviewNotFoundError,
    ReviewState,
    ReviewStatus,
    ReviewStorageError,
    ReviewStoreBusyError,
    StaleReviewVersionError,
    format_timestamp,
    plan_decision,
    validate_note,
)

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

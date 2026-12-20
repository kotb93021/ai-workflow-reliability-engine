"""Human review queue and review decisions (REQ-045 to REQ-048, ADR-020).

Recording a decision is bookkeeping about a review case. It never approves an invoice, never
changes the stored workflow evidence and never triggers a payment or a notification.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query

from awre.api.dependencies import AppRuntime, get_runtime, with_stores
from awre.api.errors import ApiError, database_error, not_found
from awre.api.examples import VERSION_CONFLICT_EXAMPLE, json_example
from awre.api.schemas import (
    DecisionRequest,
    DecisionResult,
    Envelope,
    ErrorEnvelope,
    ListEnvelope,
    PageInfo,
    ReviewDetailOut,
    ReviewItemOut,
)
from awre.api.views import (
    decision_out,
    review_detail_out,
    review_item_out,
    review_state_out,
)
from awre.persistence import PersistentStores, StoredReview
from awre.reviews import (
    TRANSITIONS,
    InvalidReviewNoteError,
    InvalidReviewTransitionError,
    ReviewDecision,
    ReviewNotFoundError,
    ReviewState,
    ReviewStorageError,
    ReviewStoreBusyError,
    StaleReviewVersionError,
)

router = APIRouter(prefix="/api/v1", tags=["reviews"])

ReviewOutcome = Literal[
    "READY_FOR_HUMAN_REVIEW",
    "SOURCE_VERIFICATION_REQUIRED",
    "BUSINESS_EXCEPTION",
    "DUPLICATE_CONFLICT",
]

# FastAPI types the responses mapping as dict[int | str, dict[str, Any]].
_DB_ERRORS: dict[int | str, dict[str, Any]] = {
    503: {
        "model": ErrorEnvelope,
        "description": "DATABASE_BUSY or DATABASE_UNAVAILABLE. Nothing was changed.",
    }
}


@router.get(
    "/reviews",
    response_model=ListEnvelope[ReviewItemOut],
    summary="List the review queue",
    description=(
        "Review items created by workflows, with their current review state and version, in ascending "
        "creation order. Filter by `state` and `routing_outcome`. A review item is a recommendation for a "
        "person to look at a case. It is not an approval."
    ),
    responses={
        422: {"model": ErrorEnvelope, "description": "REQUEST_VALIDATION_FAILED"},
        **_DB_ERRORS,
    },
)
async def list_reviews(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    limit: Annotated[int, Query(ge=1, le=200, description="Page size, 1 to 200.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    state: Annotated[
        ReviewState | None, Query(description="Filter by review state.")
    ] = None,
    routing_outcome: Annotated[
        ReviewOutcome | None, Query(description="Filter by the workflow outcome.")
    ] = None,
) -> ListEnvelope[ReviewItemOut]:
    page = await with_stores(
        runtime,
        lambda stores: stores.reads.list_reviews(
            limit=limit, offset=offset, state=state, routing_outcome=routing_outcome
        ),
    )
    return ListEnvelope[ReviewItemOut](
        data=[review_item_out(item) for item in page.items],
        page=PageInfo(
            limit=page.limit,
            offset=page.offset,
            total=page.total,
            next_offset=page.next_offset,
        ),
    )


@router.get(
    "/reviews/{review_item_id}",
    response_model=Envelope[ReviewDetailOut],
    summary="Get one review item with its decision history",
    description=(
        "The original review item (immutable evidence), its current state and version, and the ordered "
        "history of recorded decisions with previous and new states."
    ),
    responses={
        404: {"model": ErrorEnvelope, "description": "RESOURCE_NOT_FOUND"},
        **_DB_ERRORS,
    },
)
async def get_review(
    review_item_id: Annotated[str, Path(min_length=1, max_length=128)],
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
) -> Envelope[ReviewDetailOut]:
    def read(
        stores: PersistentStores,
    ) -> tuple[StoredReview, tuple[ReviewDecision, ...]] | None:
        stored = stores.reads.get_review(review_item_id)
        if stored is None:
            return None
        return stored, stores.reads.review_decisions(review_item_id)

    found = await with_stores(runtime, read)
    if found is None:
        raise not_found("review item")
    stored, decisions = found
    return Envelope[ReviewDetailOut](data=review_detail_out(stored, decisions))


@router.post(
    "/reviews/{review_item_id}/decision",
    response_model=Envelope[DecisionResult],
    summary="Record a review decision",
    description=(
        "Moves a review item through its documented states (OPEN, ACKNOWLEDGED, CORRECTION_REQUESTED, "
        "CLOSED) and records one decision event, atomically.\n\n"
        "`expected_version` is optimistic concurrency: if the review changed since you read it the request "
        "is rejected with 409 `REVIEW_VERSION_CONFLICT` and nothing changes. A transition the table does not "
        "allow is 409 `REVIEW_TRANSITION_INVALID`. The API is unauthenticated: no reviewer identity is "
        "claimed or stored. **Closing a review is not an approval of the invoice and triggers no payment, "
        "notification or webhook.**"
    ),
    responses={
        404: {"model": ErrorEnvelope, "description": "RESOURCE_NOT_FOUND"},
        409: {
            "model": ErrorEnvelope,
            "description": "REVIEW_VERSION_CONFLICT or REVIEW_TRANSITION_INVALID",
            "content": json_example(VERSION_CONFLICT_EXAMPLE),
        },
        422: {
            "model": ErrorEnvelope,
            "description": "REQUEST_VALIDATION_FAILED or REVIEW_NOTE_INVALID",
        },
        **_DB_ERRORS,
    },
)
async def decide_review(
    review_item_id: Annotated[str, Path(min_length=1, max_length=128)],
    body: DecisionRequest,
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
) -> Envelope[DecisionResult]:
    try:
        outcome = await with_stores(
            runtime,
            lambda stores: stores.reviews.decide(
                review_item_id, body.disposition, body.note, body.expected_version
            ),
        )
    except ReviewNotFoundError as error:
        raise not_found("review item") from error
    except StaleReviewVersionError as error:
        raise ApiError(
            409,
            "REVIEW_VERSION_CONFLICT",
            "The review changed since it was read. Nothing was recorded. Read it again and retry.",
            details={
                "expected_version": error.expected,
                "current_version": error.current_version,
                "current_state": error.current_state.value,
            },
        ) from error
    except InvalidReviewTransitionError as error:
        allowed = sorted(
            disposition.value
            for (state, disposition) in TRANSITIONS
            if state is error.state
        )
        raise ApiError(
            409,
            "REVIEW_TRANSITION_INVALID",
            "That decision is not allowed from the current review state. Nothing was recorded.",
            details={
                "current_state": error.state.value,
                "disposition": error.disposition.value,
                "allowed_dispositions": allowed,
            },
        ) from error
    except InvalidReviewNoteError as error:
        raise ApiError(
            422,
            "REVIEW_NOTE_INVALID",
            "The note must be 1 to 500 characters without control characters.",
        ) from error
    except (ReviewStoreBusyError, ReviewStorageError) as error:
        raise database_error(error) from error
    return Envelope[DecisionResult](
        data=DecisionResult(
            decision=decision_out(outcome.decision),
            review=review_state_out(outcome.status),
        )
    )

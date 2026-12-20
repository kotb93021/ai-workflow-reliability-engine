"""Table-driven mapping from workflow results to HTTP (REQ-041, ADR-019).

HTTP success means "the workflow ran to a stored, explainable conclusion". It does not mean the
invoice is correct: ``BUSINESS_EXCEPTION`` and ``SOURCE_VERIFICATION_REQUIRED`` are HTTP 200 with
the outcome in the body. Anything that is not a stored conclusion (a failure, a conflict, an
unknown outcome) is an error response. The mapping fails closed: an outcome that is not in the
table is a 500, never a 200.
"""

from __future__ import annotations

from typing import Any

from awre.api.errors import ApiError
from awre.workflows.decisions import ExceptionCategory
from awre.workflows.states import RoutingOutcome

#: Outcomes that are reported as HTTP 200. The workflow outcome itself is in ``data.outcome``.
SUCCESS_OUTCOMES: frozenset[RoutingOutcome] = frozenset(
    {
        RoutingOutcome.READY_FOR_HUMAN_REVIEW,
        RoutingOutcome.SOURCE_VERIFICATION_REQUIRED,
        RoutingOutcome.BUSINESS_EXCEPTION,
        RoutingOutcome.DUPLICATE_BLOCKED,
        RoutingOutcome.DUPLICATE_CONFLICT,
        RoutingOutcome.IDEMPOTENT_REPLAY,
    }
)

#: Outcomes that are never HTTP 200. Together with SUCCESS_OUTCOMES this covers every outcome.
ERROR_OUTCOMES: frozenset[RoutingOutcome] = frozenset(
    {
        RoutingOutcome.IDEMPOTENCY_CONFLICT,
        RoutingOutcome.RETRYABLE_FAILURE,
        RoutingOutcome.PROCESSING_FAILED,
    }
)

_RETRY_INSTRUCTION = "Retry with the same Idempotency-Key and the same documents. Do not generate a new key."

_PROVIDER_RETRYABLE: dict[ExceptionCategory, tuple[str, str]] = {
    ExceptionCategory.PROVIDER_TIMEOUT: (
        "PROVIDER_TIMEOUT",
        "The extraction provider timed out.",
    ),
    ExceptionCategory.PROVIDER_RATE_LIMIT: (
        "PROVIDER_RATE_LIMITED",
        "The extraction provider rate limited the request.",
    ),
    ExceptionCategory.PROVIDER_UNAVAILABLE: (
        "PROVIDER_UNAVAILABLE",
        "The extraction provider is unavailable.",
    ),
}

_INTERNAL_RETRYABLE: dict[str, tuple[str, str]] = {
    "COMMIT_OUTCOME_UNCERTAIN": (
        "COMMIT_OUTCOME_UNCERTAIN",
        "The database commit outcome is unknown. The result may or may not have been stored. "
        "It must not be treated as a success or as a failure.",
    ),
    "TRANSACTION_ROLLED_BACK": (
        "TRANSACTION_ROLLED_BACK",
        "The database transaction was rolled back. Nothing was stored.",
    ),
    "TRANSACTION_NOT_STARTED": (
        "DATABASE_BUSY",
        "The database write lock was not acquired. Nothing was stored.",
    ),
    "REGISTRY_FAILURE": (
        "STORAGE_FAILURE_RETRYABLE",
        "A storage failure occurred. Nothing was stored.",
    ),
    "LEDGER_FAILURE": (
        "STORAGE_FAILURE_RETRYABLE",
        "A storage failure occurred. Nothing was stored.",
    ),
}

#: Ingestion error suffix (reason codes are ``<ROLE>_<CODE>``) to HTTP.
_INGESTION: tuple[tuple[str, int, str, str], ...] = (
    (
        "_UNSUPPORTED_FORMAT",
        415,
        "UNSUPPORTED_DOCUMENT_FORMAT",
        "A document format is not supported.",
    ),
    (
        "_FILE_TOO_LARGE",
        413,
        "FILE_TOO_LARGE",
        "A document is larger than the per-file limit.",
    ),
    ("_EMPTY_FILE", 422, "DOCUMENT_EMPTY", "A document is empty."),
    ("_INVALID_UTF8", 422, "DOCUMENT_INVALID", "A document is not valid UTF-8 text."),
    ("_MALFORMED_PDF", 422, "DOCUMENT_INVALID", "A PDF document is malformed."),
    ("_ENCRYPTED_PDF", 422, "DOCUMENT_INVALID", "A PDF document is encrypted."),
    (
        "_NO_EXTRACTABLE_TEXT",
        422,
        "DOCUMENT_INVALID",
        "A PDF document has no extractable text.",
    ),
    (
        "_PAGE_LIMIT_EXCEEDED",
        422,
        "DOCUMENT_INVALID",
        "A PDF document has too many pages.",
    ),
)


def _failure_error(result: Any, mode: str, summary: dict[str, Any]) -> ApiError:
    outcome = result.routing_outcome
    info = result.exception
    category = None if info is None else info.category
    reason = None if info is None else info.reason_code
    codes = tuple(result.reason_codes)

    if outcome is RoutingOutcome.IDEMPOTENCY_CONFLICT:
        return ApiError(
            409,
            "IDEMPOTENCY_KEY_CONFLICT",
            "This Idempotency-Key was already used for a different request. Nothing was changed.",
            details={
                "original_workflow_execution_id": result.original_workflow_execution_id
            },
            workflow=summary,
        )

    if outcome is RoutingOutcome.RETRYABLE_FAILURE:
        code, message = (
            "WORKFLOW_RETRYABLE_FAILURE",
            "The workflow failed with a retryable error.",
        )
        if category in _PROVIDER_RETRYABLE:
            code, message = _PROVIDER_RETRYABLE[category]
        elif reason in _INTERNAL_RETRYABLE:
            code, message = _INTERNAL_RETRYABLE[reason]
        return ApiError(
            503,
            code,
            message,
            retryable=True,
            details={
                "retry_with_same_request": True,
                "instruction": _RETRY_INSTRUCTION,
            },
            workflow=summary,
        )

    # PROCESSING_FAILED
    if category is ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT:
        for suffix, status, code, message in _INGESTION:
            if any(item.endswith(suffix) for item in codes):
                return ApiError(status, code, message, workflow=summary)
        return ApiError(
            422,
            "DOCUMENT_STRUCTURALLY_INVALID",
            "A document could not be processed.",
            workflow=summary,
        )
    if category is ExceptionCategory.PROVIDER_AUTHENTICATION:
        return ApiError(
            502,
            "PROVIDER_AUTHENTICATION_FAILED",
            "The extraction provider rejected its credentials.",
            workflow=summary,
        )
    if category is ExceptionCategory.PROVIDER_CONFIGURATION:
        if mode == "offline":
            return ApiError(
                422,
                "DEMO_DOCUMENT_NOT_SUPPORTED",
                "The offline demo extractor only reads the documented synthetic sample documents.",
                workflow=summary,
            )
        return ApiError(
            502,
            "PROVIDER_CONFIGURATION_ERROR",
            "The extraction provider is misconfigured.",
            workflow=summary,
        )
    if category is ExceptionCategory.INVALID_PROVIDER_RESPONSE:
        return ApiError(
            502,
            "PROVIDER_INVALID_RESPONSE",
            "The extraction provider returned an unusable response.",
            workflow=summary,
        )
    return ApiError(
        500,
        "WORKFLOW_PROCESSING_FAILED",
        "The workflow could not be processed.",
        workflow=summary,
    )


def error_for_result(
    result: Any, mode: str, summary: dict[str, Any]
) -> ApiError | None:
    """Return the API error for a workflow result, or ``None`` if it is an HTTP 200 outcome.

    An outcome that is in neither documented set fails closed as a server error.
    """

    outcome = result.routing_outcome
    if outcome in SUCCESS_OUTCOMES:
        return None
    if outcome in ERROR_OUTCOMES:
        return _failure_error(result, mode, summary)
    return ApiError(
        500,
        "WORKFLOW_PROCESSING_FAILED",
        "The workflow returned an unrecognized outcome. It was not reported as a success.",
        workflow=summary,
    )

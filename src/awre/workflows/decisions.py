"""Exception categories, retry disposition, and the versioned workflow policy (REQ-023).

The retry disposition is a documented policy, not an automatic behavior: this
package never retries by itself. Messages here are fixed strings or category
names. Nothing in this module carries a provider message, a secret, or raw
document text.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

WORKFLOW_POLICY_VERSION = "workflow-policy-v1"


class ExceptionCategory(str, Enum):
    INVALID_OR_UNSUPPORTED_DOCUMENT = "INVALID_OR_UNSUPPORTED_DOCUMENT"
    PROVIDER_AUTHENTICATION = "PROVIDER_AUTHENTICATION"
    PROVIDER_CONFIGURATION = "PROVIDER_CONFIGURATION"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_RATE_LIMIT = "PROVIDER_RATE_LIMIT"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    INVALID_PROVIDER_RESPONSE = "INVALID_PROVIDER_RESPONSE"
    UNSUPPORTED_OR_CONTRADICTED_EXTRACTION = "UNSUPPORTED_OR_CONTRADICTED_EXTRACTION"
    MISSING_INFORMATION = "MISSING_INFORMATION"
    AMBIGUOUS_EVIDENCE = "AMBIGUOUS_EVIDENCE"
    BUSINESS_RULE_VIOLATION = "BUSINESS_RULE_VIOLATION"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    CONFLICTING_DUPLICATE = "CONFLICTING_DUPLICATE"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    REGISTRY_OR_INTERNAL_FAILURE = "REGISTRY_OR_INTERNAL_FAILURE"


@dataclass(frozen=True)
class RetryDisposition:
    """Whether a retry of the same request may succeed, and whether a person must act first."""

    retryable: bool
    requires_intervention: bool


#: Disposition per category. Retryable categories are transient by nature.
DISPOSITIONS: dict[ExceptionCategory, RetryDisposition] = {
    ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT: RetryDisposition(False, True),
    ExceptionCategory.PROVIDER_AUTHENTICATION: RetryDisposition(False, True),
    ExceptionCategory.PROVIDER_CONFIGURATION: RetryDisposition(False, True),
    ExceptionCategory.PROVIDER_TIMEOUT: RetryDisposition(True, False),
    ExceptionCategory.PROVIDER_RATE_LIMIT: RetryDisposition(True, False),
    ExceptionCategory.PROVIDER_UNAVAILABLE: RetryDisposition(True, False),
    ExceptionCategory.INVALID_PROVIDER_RESPONSE: RetryDisposition(False, True),
    ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION: RetryDisposition(
        False, True
    ),
    ExceptionCategory.MISSING_INFORMATION: RetryDisposition(False, True),
    ExceptionCategory.AMBIGUOUS_EVIDENCE: RetryDisposition(False, True),
    ExceptionCategory.BUSINESS_RULE_VIOLATION: RetryDisposition(False, True),
    ExceptionCategory.DUPLICATE_INVOICE: RetryDisposition(False, False),
    ExceptionCategory.CONFLICTING_DUPLICATE: RetryDisposition(False, True),
    ExceptionCategory.IDEMPOTENCY_CONFLICT: RetryDisposition(False, True),
    ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE: RetryDisposition(False, True),
}

#: Reason codes that make a REGISTRY_OR_INTERNAL_FAILURE retryable (a store failed; nothing was
#: decided). Every other internal failure, such as an unexpected component outcome, is not.
#: ``TRANSACTION_NOT_STARTED``, ``TRANSACTION_ROLLED_BACK`` and ``COMMIT_OUTCOME_UNCERTAIN`` come
#: from the atomic finalization transaction (ADR-018): a retry with the same key is safe in all
#: three cases.
RETRYABLE_INTERNAL_REASON_CODES = frozenset(
    {
        "REGISTRY_FAILURE",
        "LEDGER_FAILURE",
        "TRANSACTION_NOT_STARTED",
        "TRANSACTION_ROLLED_BACK",
        "COMMIT_OUTCOME_UNCERTAIN",
    }
)

#: Provider error categories (``awre.extraction.errors``) mapped to exception categories.
PROVIDER_CATEGORY_MAP: dict[str, ExceptionCategory] = {
    "authentication": ExceptionCategory.PROVIDER_AUTHENTICATION,
    "permission": ExceptionCategory.PROVIDER_AUTHENTICATION,
    "configuration": ExceptionCategory.PROVIDER_CONFIGURATION,
    "unsupported_model": ExceptionCategory.PROVIDER_CONFIGURATION,
    "timeout": ExceptionCategory.PROVIDER_TIMEOUT,
    "rate_limit": ExceptionCategory.PROVIDER_RATE_LIMIT,
    "service_unavailable": ExceptionCategory.PROVIDER_UNAVAILABLE,
    "invalid_response": ExceptionCategory.INVALID_PROVIDER_RESPONSE,
    "refused_or_blocked": ExceptionCategory.INVALID_PROVIDER_RESPONSE,
}


def category_for_provider_failure(provider_category: str | None) -> ExceptionCategory:
    """Map a provider error category to an exception category.

    An unknown or missing category is an internal failure that is not retryable
    (fail closed), never a guess.
    """

    if provider_category is None:
        return ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    return PROVIDER_CATEGORY_MAP.get(
        provider_category, ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    )


def disposition_for(
    category: ExceptionCategory, reason_code: str | None = None
) -> RetryDisposition:
    """Return the retry disposition for a category and, for internal failures, a reason code."""

    if (
        category is ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
        and reason_code in RETRYABLE_INTERNAL_REASON_CODES
    ):
        return RetryDisposition(True, False)
    return DISPOSITIONS[category]


@dataclass(frozen=True)
class WorkflowPolicy:
    """The workflow policy. Only its version enters the workflow request fingerprint."""

    version: str = WORKFLOW_POLICY_VERSION


DEFAULT_WORKFLOW_POLICY = WorkflowPolicy()

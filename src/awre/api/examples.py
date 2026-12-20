"""Synthetic OpenAPI examples. Every value is invented sample data: no credentials, no real paths,
no real identities."""

from __future__ import annotations

from typing import Any

_DOC_CONTRACT = "36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7"
_DOC_INVOICE = "1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2"

SUBMISSION_SUCCESS: dict[str, Any] = {
    "api_version": "v1",
    "data": {
        "workflow_execution_id": "0f6c1d2e3a4b4c5d8e9f001122334455",
        "outcome": "READY_FOR_HUMAN_REVIEW",
        "final_state": "ROUTED",
        "idempotency_key": "invoice-2001-attempt-1",
        "idempotency_outcome": "FIRST_EXECUTION",
        "original_workflow_execution_id": None,
        "original_outcome": None,
        "reason_codes": ["BUSINESS_RULES_PASSED", "NEW_BUSINESS_IDENTITY"],
        "exception_category": None,
        "retry_eligible": False,
        "requires_intervention": False,
        "contract": {
            "role": "contract",
            "document_id": _DOC_CONTRACT,
            "content_sha256": _DOC_CONTRACT,
            "source_filename": "contract.txt",
        },
        "invoice": {
            "role": "invoice",
            "document_id": _DOC_INVOICE,
            "content_sha256": _DOC_INVOICE,
            "source_filename": "invoice.txt",
        },
        "business_outcome": "BUSINESS_RULES_PASSED",
        "deduplication_classification": "NEW_INVOICE",
        "invoice_registered_by_this_execution": True,
        "registered_record_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
        "review": {
            "review_item_id": "9a8b7c6d5e4f30211203f4e5d6c7b8a9",
            "state": "OPEN",
            "version": 1,
        },
        "provider_mode": "offline",
        "simulated": True,
        "submitted_filenames": {
            "contract": "valid-contract-001.txt",
            "invoice": "matching-invoice-001.txt",
        },
        "financial_approval": False,
        "payment_action": False,
    },
}


def error_example(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "api_version": "v1",
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "details": {} if details is None else details,
        },
    }


CONFLICT_EXAMPLE = error_example(
    "IDEMPOTENCY_KEY_CONFLICT",
    "This Idempotency-Key was already used for a different request. Nothing was changed.",
    details={"original_workflow_execution_id": "0f6c1d2e3a4b4c5d8e9f001122334455"},
)
UNCERTAIN_EXAMPLE = error_example(
    "COMMIT_OUTCOME_UNCERTAIN",
    "The database commit outcome is unknown. The result may or may not have been stored. "
    "It must not be treated as a success or as a failure.",
    retryable=True,
    details={
        "retry_with_same_request": True,
        "instruction": "Retry with the same Idempotency-Key and the same documents. Do not generate a new key.",
    },
)
VERSION_CONFLICT_EXAMPLE = error_example(
    "REVIEW_VERSION_CONFLICT",
    "The review changed since it was read. Nothing was recorded. Read it again and retry.",
    details={
        "expected_version": 1,
        "current_version": 2,
        "current_state": "ACKNOWLEDGED",
    },
)


def json_example(value: dict[str, Any]) -> dict[str, Any]:
    return {"application/json": {"example": value}}

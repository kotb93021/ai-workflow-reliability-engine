"""Workflow submission and execution history (REQ-038, REQ-040, REQ-041, REQ-043, ADR-019)."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Header, Path, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from awre.api.dependencies import AppRuntime, get_runtime, with_stores
from awre.api.errors import ApiError, not_found
from awre.api.examples import (
    CONFLICT_EXAMPLE,
    SUBMISSION_SUCCESS,
    UNCERTAIN_EXAMPLE,
    json_example,
)
from awre.api.outcomes import error_for_result
from awre.api.schemas import (
    Envelope,
    ErrorEnvelope,
    ListEnvelope,
    PageInfo,
    SubmissionData,
    WorkflowDetail,
    WorkflowSummary,
)
from awre.api.uploads import ValidatedUpload, request_workspace, validate_upload
from awre.api.views import summary_fields, workflow_detail, workflow_summary
from awre.config import use_settings
from awre.deduplication import InvalidIdempotencyKeyError, validate_idempotency_key
from awre.reviews import ReviewStatus
from awre.workflows.models import WorkflowResult

LOGGER = logging.getLogger("awre.api")
router = APIRouter(prefix="/api/v1", tags=["workflows"])

StoredOutcome = Literal[
    "READY_FOR_HUMAN_REVIEW",
    "SOURCE_VERIFICATION_REQUIRED",
    "BUSINESS_EXCEPTION",
    "DUPLICATE_BLOCKED",
    "DUPLICATE_CONFLICT",
]

# FastAPI types the responses mapping as dict[int | str, dict[str, Any]].
# Annotating this OpenAPI table keeps that public shape without widening domain types.
_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ErrorEnvelope,
        "description": "MALFORMED_REQUEST: unparsable multipart body, extra fields or files.",
    },
    409: {
        "model": ErrorEnvelope,
        "description": "IDEMPOTENCY_KEY_CONFLICT: the key was used for a different request.",
        "content": json_example(CONFLICT_EXAMPLE),
    },
    413: {
        "model": ErrorEnvelope,
        "description": "REQUEST_TOO_LARGE or FILE_TOO_LARGE.",
    },
    415: {
        "model": ErrorEnvelope,
        "description": "UNSUPPORTED_DOCUMENT_FORMAT or DOCUMENT_TYPE_MISMATCH.",
    },
    422: {
        "model": ErrorEnvelope,
        "description": (
            "IDEMPOTENCY_KEY_REQUIRED, IDEMPOTENCY_KEY_INVALID, REQUEST_VALIDATION_FAILED, DOCUMENT_EMPTY, "
            "DOCUMENT_INVALID or DEMO_DOCUMENT_NOT_SUPPORTED."
        ),
    },
    500: {
        "model": ErrorEnvelope,
        "description": "INTERNAL_ERROR or WORKFLOW_PROCESSING_FAILED.",
    },
    502: {
        "model": ErrorEnvelope,
        "description": "PROVIDER_AUTHENTICATION_FAILED, PROVIDER_CONFIGURATION_ERROR or PROVIDER_INVALID_RESPONSE.",
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "Retryable: PROVIDER_TIMEOUT, PROVIDER_RATE_LIMITED, PROVIDER_UNAVAILABLE, DATABASE_BUSY, "
            "TRANSACTION_ROLLED_BACK, STORAGE_FAILURE_RETRYABLE or COMMIT_OUTCOME_UNCERTAIN. Retry with the same "
            "Idempotency-Key and the same documents."
        ),
        "content": json_example(UNCERTAIN_EXAMPLE),
    },
}


def _process(
    runtime: AppRuntime, uploads: tuple[ValidatedUpload, ValidatedUpload], key: str
) -> tuple[WorkflowResult, ReviewStatus | None]:
    """Runs on a worker thread. Opens, uses and closes its own storage session there."""

    with (
        use_settings(runtime.ingestion_settings),
        request_workspace(runtime.settings.upload_temp_root, uploads) as paths,
    ):
        stores = runtime.open_stores()
        try:
            service = runtime.workflow_service_factory(stores, runtime.provider)
            result = service.run(paths["contract"], paths["invoice"], key)
            review: ReviewStatus | None = None
            review_item_id = getattr(result, "review_item_id", None)
            if review_item_id is not None:
                try:
                    review = stores.reviews.get_status(review_item_id)
                except (
                    Exception
                ) as error:  # the result is already decided; the state is informational
                    LOGGER.error(
                        "review state lookup failed (%s)", type(error).__name__
                    )
            return result, review
        finally:
            stores.close()


@router.post(
    "/workflows",
    response_model=Envelope[SubmissionData],
    summary="Submit a contract and an invoice",
    description=(
        "Runs the full AWRE workflow on one contract and one invoice (TXT or text-based PDF) and stores "
        "the terminal result durably.\n\n"
        "**HTTP 200 means the workflow reached a stored, explainable conclusion. It does not mean the "
        "invoice is correct or approved.** `BUSINESS_EXCEPTION` and `SOURCE_VERIFICATION_REQUIRED` are "
        "HTTP 200 with the outcome in `data.outcome`. Failures, conflicts and uncertain commits are "
        "non-2xx errors.\n\n"
        "**Idempotency-Key** (required header, `A-Za-z0-9._:-`, 1 to 128 characters, never trimmed): the "
        "same key with the same documents replays the stored result without calling the provider; the same "
        "key with a different request is a 409. For a retryable 503 (including `COMMIT_OUTCOME_UNCERTAIN`), "
        "retry with the **same** key and the **same** documents. A new key is never generated for you.\n\n"
        "In offline mode extraction is a labeled simulation that only recognizes the bundled synthetic "
        "samples. The mode is fixed by the server; no request field can change it. This API is "
        "unauthenticated and for local use. Nothing here approves an invoice or triggers a payment."
    ),
    responses={200: {"content": json_example(SUBMISSION_SUCCESS)}, **_ERRORS},
    form_limits={"max_files": 2, "max_fields": 0, "max_part_size": 1024},
)
async def submit_workflow(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    contract: Annotated[
        UploadFile, File(description="The contract document (.txt or text-based .pdf).")
    ],
    invoice: Annotated[
        UploadFile, File(description="The invoice document (.txt or text-based .pdf).")
    ],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Required. 1 to 128 characters from A-Z a-z 0-9 . _ : - (never trimmed).",
            examples=["invoice-2001-attempt-1"],
        ),
    ] = None,
) -> Envelope[SubmissionData]:
    if idempotency_key is None:
        raise ApiError(
            422, "IDEMPOTENCY_KEY_REQUIRED", "The Idempotency-Key header is required."
        )
    try:
        validate_idempotency_key(idempotency_key)
    except InvalidIdempotencyKeyError as error:
        raise ApiError(
            422,
            "IDEMPOTENCY_KEY_INVALID",
            "The Idempotency-Key must be 1 to 128 characters from A-Z a-z 0-9 . _ : - with no surrounding spaces.",
        ) from error

    limit = runtime.settings.max_file_bytes
    contract_bytes = await contract.read(limit + 1)
    invoice_bytes = await invoice.read(limit + 1)
    uploads = (
        validate_upload(
            "contract", contract.filename, contract.content_type, contract_bytes, limit
        ),
        validate_upload(
            "invoice", invoice.filename, invoice.content_type, invoice_bytes, limit
        ),
    )

    result, review = await run_in_threadpool(
        _process, runtime, uploads, idempotency_key
    )

    try:
        summary = workflow_summary(result, review).model_dump(mode="json")
    except Exception:  # an unrecognizable result must still fail closed
        summary = {"outcome": str(getattr(result, "routing_outcome", None))}
    failure = error_for_result(result, runtime.mode, summary)
    if failure is not None:
        raise failure
    return Envelope[SubmissionData](
        data=SubmissionData(
            **summary_fields(result, review),
            provider_mode=runtime.settings.mode,
            simulated=runtime.simulated,
            submitted_filenames={
                upload.role: upload.display_name for upload in uploads
            },
        )
    )


@router.get(
    "/workflows",
    response_model=ListEnvelope[WorkflowSummary],
    summary="List stored workflow executions",
    description=(
        "Stored terminal executions in ascending creation order (oldest first), so new rows never shift "
        "earlier pages. Only stored outcomes appear: replays, idempotency conflicts and failed or "
        "retryable submissions are not stored."
    ),
    responses={422: _ERRORS[422], 503: _ERRORS[503]},
)
async def list_workflows(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    limit: Annotated[int, Query(ge=1, le=200, description="Page size, 1 to 200.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    outcome: Annotated[
        StoredOutcome | None, Query(description="Filter by stored routing outcome.")
    ] = None,
) -> ListEnvelope[WorkflowSummary]:
    page = await with_stores(
        runtime,
        lambda stores: stores.reads.list_workflows(
            limit=limit, offset=offset, outcome=outcome
        ),
    )
    return ListEnvelope[WorkflowSummary](
        data=[workflow_summary(item.result, item.review) for item in page.items],
        page=PageInfo(
            limit=page.limit,
            offset=page.offset,
            total=page.total,
            next_offset=page.next_offset,
        ),
    )


@router.get(
    "/workflows/{execution_id}",
    response_model=Envelope[WorkflowDetail],
    summary="Get one stored workflow execution",
    description="Stages, ordered events, reason codes, business findings and duplicate evidence of one stored execution.",
    responses={
        404: {"model": ErrorEnvelope, "description": "RESOURCE_NOT_FOUND"},
        503: _ERRORS[503],
    },
)
async def get_workflow(
    execution_id: Annotated[str, Path(min_length=1, max_length=128)],
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
) -> Envelope[WorkflowDetail]:
    stored = await with_stores(
        runtime, lambda stores: stores.reads.get_workflow(execution_id)
    )
    if stored is None:
        raise not_found("workflow execution")
    return Envelope[WorkflowDetail](data=workflow_detail(stored))

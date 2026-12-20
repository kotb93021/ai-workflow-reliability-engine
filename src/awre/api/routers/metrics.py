"""Operational metrics from persisted data only (REQ-044, ADR-019)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from awre.api.dependencies import AppRuntime, get_runtime, with_stores
from awre.api.schemas import Envelope, ErrorEnvelope, MetricsData

router = APIRouter(prefix="/api/v1", tags=["metrics"])

DEFINITIONS = {
    "workflow_executions_total": "Stored terminal workflow executions.",
    "workflow_executions_by_outcome": "Stored executions per stored routing outcome (zero-filled).",
    "invoice_records_total": "Invoices registered by workflows.",
    "review_items_total": "Review items created by workflows.",
    "review_items_by_state": "Review items per review state (zero-filled).",
    "review_decisions_total": "Recorded review decision events.",
    "open_review_cases": "Review items whose state is not CLOSED.",
}

NOT_REPORTED = [
    "idempotent replays",
    "idempotency conflicts",
    "rejected or failed submissions",
    "retryable failures",
    "provider calls and latencies",
    "extraction accuracy",
]


@router.get(
    "/metrics",
    response_model=Envelope[MetricsData],
    summary="Operational metrics",
    description=(
        "Counts of persisted rows read in one consistent snapshot. Statistics that are not persisted "
        "(replays, conflicts, failures, provider calls, latency, accuracy) are not reported and are "
        "listed in `not_reported`."
    ),
    responses={
        503: {
            "model": ErrorEnvelope,
            "description": "DATABASE_BUSY or DATABASE_UNAVAILABLE",
        }
    },
)
async def get_metrics(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
) -> Envelope[MetricsData]:
    metrics = await with_stores(runtime, lambda stores: stores.reads.metrics())
    return Envelope[MetricsData](
        data=MetricsData(
            schema_version=metrics.schema_version,
            workflow_executions_total=metrics.workflow_executions_total,
            workflow_executions_by_outcome=metrics.workflow_executions_by_outcome,
            invoice_records_total=metrics.invoice_records_total,
            review_items_total=metrics.review_items_total,
            review_items_by_state=metrics.review_items_by_state,
            review_decisions_total=metrics.review_decisions_total,
            open_review_cases=metrics.open_review_cases,
            definitions=DEFINITIONS,
            not_reported=NOT_REPORTED,
        )
    )

"""Registered invoice history (REQ-043, ADR-019)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from awre.api.dependencies import AppRuntime, get_runtime, with_stores
from awre.api.schemas import (
    ErrorEnvelope,
    InvoiceOut,
    ListEnvelope,
    PageInfo,
    invoice_out,
)

router = APIRouter(prefix="/api/v1", tags=["invoices"])


@router.get(
    "/invoices",
    response_model=ListEnvelope[InvoiceOut],
    summary="List registered invoice records",
    description=(
        "Invoices that passed source verification and business-identity checks and were registered by a "
        "workflow, in ascending registration order. Amounts are exact decimal text, never floats. A "
        "registered invoice is recorded as seen. It is not approved and not paid."
    ),
    responses={
        422: {"model": ErrorEnvelope, "description": "REQUEST_VALIDATION_FAILED"},
        503: {
            "model": ErrorEnvelope,
            "description": "DATABASE_BUSY or DATABASE_UNAVAILABLE",
        },
    },
)
async def list_invoices(
    runtime: Annotated[AppRuntime, Depends(get_runtime)],
    limit: Annotated[int, Query(ge=1, le=200, description="Page size, 1 to 200.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
    invoice_id: Annotated[
        str | None,
        Query(
            min_length=1, max_length=128, description="Exact invoice id as registered."
        ),
    ] = None,
    currency: Annotated[
        str | None,
        Query(min_length=1, max_length=16, description="Exact currency code."),
    ] = None,
) -> ListEnvelope[InvoiceOut]:
    page = await with_stores(
        runtime,
        lambda stores: stores.reads.list_invoices(
            limit=limit, offset=offset, invoice_id=invoice_id, currency=currency
        ),
    )
    return ListEnvelope[InvoiceOut](
        data=[invoice_out(record) for record in page.items],
        page=PageInfo(
            limit=page.limit,
            offset=page.offset,
            total=page.total,
            next_offset=page.next_offset,
        ),
    )

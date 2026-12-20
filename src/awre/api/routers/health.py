"""``GET /health``: liveness plus the schema version. Never calls an extraction provider."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from awre.api.dependencies import AppRuntime, get_runtime, with_stores
from awre.api.errors import database_error
from awre.api.schemas import ErrorEnvelope, HealthData
from awre.persistence.errors import PersistenceError
from awre.persistence.reads import ReadError

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthData,
    summary="Service health",
    description=(
        "Reports the configured extraction mode and the database schema version. It reads the local "
        "database only. It never calls an external provider, so it is safe to poll."
    ),
    responses={
        503: {
            "model": ErrorEnvelope,
            "description": "The database is busy or unavailable.",
        }
    },
)
async def health(runtime: Annotated[AppRuntime, Depends(get_runtime)]) -> HealthData:
    try:
        version = await with_stores(
            runtime, lambda stores: stores.reads.schema_version()
        )
    except (PersistenceError, ReadError) as error:
        raise database_error(error) from error
    return HealthData(
        status="ok",
        mode=runtime.settings.mode,
        simulated=runtime.simulated,
        provider=runtime.provider.name,
        schema_version=version,
    )

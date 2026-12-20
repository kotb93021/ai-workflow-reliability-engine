"""Application runtime and request-scoped storage access (REQ-038, ADR-019).

The runtime is built once at startup and holds only trusted, immutable configuration and
factories. Storage sessions are NOT shared: every request opens its own ``PersistentStores`` on
its own worker thread, uses it there and closes it in the same thread (SQLite connections are
bound to the thread that created them). Handlers are ``async`` and push blocking work to the
thread pool, so the event loop is never blocked by SQLite, ingestion or extraction.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from awre.api.errors import ApiError
from awre.api.settings import ApiSettings
from awre.business import BusinessValidationService
from awre.config import Settings
from awre.deduplication import DeduplicationService
from awre.extraction.provider import ExtractionProvider
from awre.persistence import PersistentStores, open_stores
from awre.pipeline.service import FoundationPipeline
from awre.workflows import WorkflowService

T = TypeVar("T")

StoreFactory = Callable[[], PersistentStores]
WorkflowServiceFactory = Callable[
    [PersistentStores, ExtractionProvider], WorkflowService
]


def default_workflow_service(
    stores: PersistentStores, provider: ExtractionProvider
) -> WorkflowService:
    """The real workflow on durable storage. The route holds no business or extraction logic."""

    return WorkflowService(
        FoundationPipeline(provider),
        BusinessValidationService(),
        DeduplicationService(stores.registry),
        stores.ledger,
        finalization=stores.boundary,
    )


@dataclass(frozen=True)
class AppRuntime:
    settings: ApiSettings
    provider: ExtractionProvider
    ingestion_settings: Settings
    open_stores: StoreFactory
    workflow_service_factory: WorkflowServiceFactory

    @property
    def mode(self) -> str:
        return self.settings.mode

    @property
    def simulated(self) -> bool:
        return self.settings.mode == "offline"


def make_store_factory(settings: ApiSettings) -> StoreFactory:
    def factory() -> PersistentStores:
        return open_stores(
            settings.database_path,
            busy_timeout_ms=settings.busy_timeout_ms,
            initialize=False,
        )

    return factory


def ingestion_settings_for(
    settings: ApiSettings, base: Settings | None = None
) -> Settings:
    """Settings the ingestion layer sees inside a request. They carry the API limits."""

    if base is None:
        base = Settings(openai_api_key=None, openai_model=None)
    return dataclasses.replace(
        base,
        max_file_bytes=settings.max_file_bytes,
        max_pdf_pages=settings.max_pdf_pages,
    )


def get_runtime(request: Request) -> AppRuntime:
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is None:
        raise ApiError(
            503,
            "SERVICE_NOT_READY",
            "The service has not finished starting.",
            retryable=True,
        )
    return runtime  # type: ignore[no-any-return]


def _in_worker(runtime: AppRuntime, work: Callable[[PersistentStores], T]) -> T:
    stores = runtime.open_stores()
    try:
        return work(stores)
    finally:
        stores.close()


async def with_stores(runtime: AppRuntime, work: Callable[[PersistentStores], T]) -> T:
    """Run ``work`` on a worker thread with a storage session opened and closed on that thread."""

    return await run_in_threadpool(_in_worker, runtime, work)


def json_list(items: Any) -> list[dict[str, Any]]:
    return [item.model_dump(mode="json") for item in items]

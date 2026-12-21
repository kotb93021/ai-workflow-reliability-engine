"""FastAPI application factory (REQ-038 to REQ-050, ADR-019).

``create_app`` builds an independent application. Configuration, the extraction provider, the
workflow service factory and the storage factory are injectable, which is how the tests run the
real application against real SQLite files with only the extraction boundary replaced.

Startup is explicit: the database schema is initialized (a newer schema fails startup) and the
provider is built once. In ``gemini`` mode a missing or disabled configuration fails startup; there
is no silent fallback to the offline simulation.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from awre.api.dependencies import (
    AppRuntime,
    WorkflowServiceFactory,
    default_workflow_service,
    ingestion_settings_for,
    make_store_factory,
)
from awre.api.errors import install_error_handlers
from awre.api.middleware import BodyLimitMiddleware
from awre.api.routers import health, invoices, metrics, reviews, workflows
from awre.api.security_headers import SecurityHeadersMiddleware
from awre.api.settings import ApiSettings
from awre.config import Settings, load_settings
from awre.dashboard import STATIC_DIR
from awre.dashboard import router as dashboard_router
from awre.extraction.errors import ExtractionError
from awre.extraction.factory import build_provider
from awre.extraction.provider import ExtractionProvider
from awre.extraction.providers.budget import BudgetedExtractionProvider
from awre.extraction.providers.offline_demo import OfflineDemoProvider
from awre.persistence import PersistentStores
from awre.persistence.database import Database

ProviderFactory = Callable[[ApiSettings], ExtractionProvider]
StoreFactory = Callable[[], PersistentStores]

API_TITLE = "AWRE Local Demo API"
API_VERSION_LABEL = "0.1.0"
_UPLOAD_PATH = "/api/v1/workflows"

API_DESCRIPTION = """\
HTTP access to the AI Workflow Reliability Engine (AWRE): submit a synthetic contract and invoice,
read durable execution history, invoice records and the human review queue, and record review
decisions.

**This is a local demo API. It has no authentication and must not be exposed publicly.** It binds
to 127.0.0.1 by default.

* Default mode is **offline and simulated**: extraction is a labeled replay for the bundled synthetic
  sample documents. It is not an AI model and does not read arbitrary documents.
* **HTTP 200 does not mean an invoice is correct.** The workflow outcome is in `data.outcome`.
* A review decision is not a financial approval. Nothing here approves, pays, notifies or calls a webhook.
* Errors use stable codes: `{"api_version", "error": {"code", "message", "retryable", "details"}}`.
"""


class ApiStartupError(RuntimeError):
    """The API cannot start with its configuration. The message never contains a secret."""


def _default_provider(
    settings: ApiSettings,
) -> tuple[ExtractionProvider, Settings | None]:
    if settings.mode == "offline":
        return OfflineDemoProvider(), None
    # Gemini mode: trusted server configuration only. It may read the local .env, by design;
    # the default offline mode never does.
    loaded = load_settings()
    if loaded.provider != "gemini":
        raise ApiStartupError(
            "gemini mode requires AWRE_PROVIDER=gemini in the server configuration"
        )
    # Fail fast, naming only the missing variables (never a value): the provider itself would only
    # discover this on the first request. There is no fallback to the offline simulation.
    missing = [
        name
        for name, present in (
            ("AWRE_ENABLE_LIVE_LLM", loaded.enable_live_llm),
            ("GEMINI_API_KEY", loaded.gemini_api_key_present),
            ("GEMINI_MODEL", bool(loaded.gemini_model)),
        )
        if not present
    ]
    if missing:
        raise ApiStartupError(
            f"gemini mode is not configured (missing: {', '.join(missing)})"
        )
    try:
        provider = build_provider(loaded)
    except ExtractionError as error:
        raise ApiStartupError(
            f"the gemini provider is not configured ({error.category})"
        ) from error
    return _apply_generation_budget(provider), loaded


def _apply_generation_budget(provider: ExtractionProvider) -> ExtractionProvider:
    """Wrap the live provider when the isolated experiment supplies a budget.

    Both variables must be set together. The default API process does not set them.
    """

    import os

    budget_text = os.environ.get("AWRE_GENERATION_BUDGET")
    counter_text = os.environ.get("AWRE_GENERATION_COUNTER_PATH")
    if budget_text is None and counter_text is None:
        return provider
    if not budget_text or not counter_text:
        raise ApiStartupError("generation budget configuration is incomplete")
    try:
        budget = int(budget_text)
    except ValueError as error:
        raise ApiStartupError("generation budget must be a positive integer") from error
    try:
        return BudgetedExtractionProvider(
            provider, budget=budget, counter_path=Path(counter_text)
        )
    except ExtractionError as error:
        raise ApiStartupError(
            f"generation budget is not usable ({error.category})"
        ) from error


def build_runtime(
    settings: ApiSettings,
    *,
    provider_factory: ProviderFactory | None = None,
    workflow_service_factory: WorkflowServiceFactory | None = None,
    store_factory: StoreFactory | None = None,
) -> AppRuntime:
    base: Settings | None = None
    if provider_factory is not None:
        provider = provider_factory(settings)
    else:
        provider, base = _default_provider(settings)
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    Database(
        settings.database_path, busy_timeout_ms=settings.busy_timeout_ms
    ).initialize()
    return AppRuntime(
        settings=settings,
        provider=provider,
        ingestion_settings=ingestion_settings_for(settings, base),
        open_stores=make_store_factory(settings)
        if store_factory is None
        else store_factory,
        workflow_service_factory=default_workflow_service
        if workflow_service_factory is None
        else workflow_service_factory,
    )


def create_app(
    settings: ApiSettings | None = None,
    *,
    provider_factory: ProviderFactory | None = None,
    workflow_service_factory: WorkflowServiceFactory | None = None,
    store_factory: StoreFactory | None = None,
) -> FastAPI:
    resolved = ApiSettings.from_environment() if settings is None else settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.runtime = build_runtime(
            resolved,
            provider_factory=provider_factory,
            workflow_service_factory=workflow_service_factory,
            store_factory=store_factory,
        )
        try:
            yield
        finally:
            app.state.runtime = None

    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION_LABEL,
        description=API_DESCRIPTION,
        lifespan=lifespan,
    )

    def limit_for(scope: Scope) -> int:
        if scope.get("method") == "POST" and scope.get("path") == _UPLOAD_PATH:
            return resolved.max_upload_body_bytes
        return resolved.max_json_body_bytes

    default_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        schema = default_openapi()
        # The header is validated explicitly (so a missing key has its own stable error code and
        # the body is parsed first), which makes it optional in the signature. It is required by
        # contract, so the document says so.
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                for parameter in operation.get("parameters", []):
                    if (
                        parameter.get("in") == "header"
                        and parameter.get("name") == "Idempotency-Key"
                    ):
                        parameter["required"] = True
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
    app.add_middleware(BodyLimitMiddleware, limit_for=limit_for)
    app.add_middleware(SecurityHeadersMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(workflows.router)
    app.include_router(invoices.router)
    app.include_router(reviews.router)
    app.include_router(metrics.router)
    app.include_router(dashboard_router)
    app.mount(
        "/dashboard/static",
        StaticFiles(directory=str(STATIC_DIR)),
        name="dashboard_static",
    )
    app.state.runtime = None
    return app

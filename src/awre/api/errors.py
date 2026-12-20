"""Stable, machine-readable API errors (REQ-041, ADR-019).

Every failure leaves the API as ``{"api_version", "error": {code, message, retryable, details}}``.
Messages are fixed strings written here. They never carry exception text, stack traces, SQL,
absolute paths, credentials, raw provider data or document text.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from awre.persistence.errors import DatabaseBusyError, PersistenceError
from awre.persistence.reads import ReadBusyError, ReadError, ReadStoredDataError
from awre.reviews import ReviewStoreBusyError

API_VERSION = "v1"
LOGGER = logging.getLogger("awre.api")

_HTTP_CODES: dict[int, tuple[str, str]] = {
    400: (
        "MALFORMED_REQUEST",
        "The request could not be parsed or contains parts that are not allowed.",
    ),
    404: ("NOT_FOUND", "No such route."),
    405: ("METHOD_NOT_ALLOWED", "This method is not allowed on this route."),
    413: ("REQUEST_TOO_LARGE", "The request body is larger than the allowed limit."),
}


class ApiError(Exception):
    """A deliberate API failure with a fixed code, HTTP status and message."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        workflow: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = {} if details is None else details
        self.workflow = workflow
        self.headers = headers


def error_payload(error: ApiError) -> dict[str, Any]:
    body: dict[str, Any] = {
        "api_version": API_VERSION,
        "error": {
            "code": error.code,
            "message": error.message,
            "retryable": error.retryable,
            "details": error.details,
        },
    }
    if error.workflow is not None:
        body["workflow"] = error.workflow
    return body


def error_response(error: ApiError) -> JSONResponse:
    return JSONResponse(
        error_payload(error), status_code=error.status_code, headers=error.headers
    )


def not_found(kind: str) -> ApiError:
    return ApiError(
        404, "RESOURCE_NOT_FOUND", f"No such {kind}.", details={"resource": kind}
    )


def database_error(error: BaseException) -> ApiError:
    """Translate a storage failure into a retryable, explicit API error. Never a success."""

    if isinstance(error, (DatabaseBusyError, ReadBusyError, ReviewStoreBusyError)):
        return ApiError(
            503,
            "DATABASE_BUSY",
            "The database is busy. Nothing was changed. Retry the request.",
            retryable=True,
        )
    if isinstance(error, ReadStoredDataError):
        return ApiError(
            500,
            "STORED_DATA_INVALID",
            "A stored record failed validation and was not returned.",
        )
    return ApiError(
        503,
        "DATABASE_UNAVAILABLE",
        "The database could not be used. Nothing was changed. Retry the request.",
        retryable=True,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def _validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Only the location and the rule that failed are reported; the submitted value is not echoed.
        problems = [
            {
                "location": [str(part) for part in item.get("loc", ())],
                "rule": str(item.get("type", "invalid")),
            }
            for item in exc.errors()
        ]
        return error_response(
            ApiError(
                422,
                "REQUEST_VALIDATION_FAILED",
                "The request did not match the documented schema.",
                details={"problems": problems},
            )
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, message = _HTTP_CODES.get(
            exc.status_code, ("HTTP_ERROR", "The request was rejected.")
        )
        return error_response(
            ApiError(exc.status_code, code, message, headers=dict(exc.headers or {}))
        )

    @app.exception_handler(PersistenceError)
    async def _persistence(request: Request, exc: PersistenceError) -> JSONResponse:
        LOGGER.error("storage failure (%s)", type(exc).__name__)
        return error_response(database_error(exc))

    @app.exception_handler(ReadError)
    async def _read(request: Request, exc: ReadError) -> JSONResponse:
        LOGGER.error("read failure (%s)", type(exc).__name__)
        return error_response(database_error(exc))

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Only the exception class name is logged: no message, no stack, no values.
        LOGGER.error("unexpected failure (%s)", type(exc).__name__)
        return error_response(
            ApiError(
                500,
                "INTERNAL_ERROR",
                "An unexpected internal error occurred. Nothing was reported as success.",
            )
        )

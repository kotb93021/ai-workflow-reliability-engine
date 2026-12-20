"""Request body size enforcement (REQ-040, ADR-019).

A pure ASGI middleware. A declared ``Content-Length`` over the limit is refused before the body is
read, but the declared length is never trusted: the bytes that actually arrive are counted, so a
lying, absent or chunked length cannot get past the limit. The response is the API's own JSON
error, not a framework default.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from awre.api.errors import API_VERSION

LimitFor = Callable[[Scope], int]


class _BodyTooLarge(StarletteHTTPException):
    """An HTTP 413. Being an HTTPException lets it pass through FastAPI's body parsing unchanged
    (which turns other exceptions into a generic 400) and reach the 413 error handler."""

    def __init__(self) -> None:
        super().__init__(status_code=413)


async def _send_error(
    send: Send, status: int, code: str, message: str, limit: int
) -> None:
    body = json.dumps(
        {
            "api_version": API_VERSION,
            "error": {
                "code": code,
                "message": message,
                "retryable": False,
                "details": {"limit_bytes": limit},
            },
        }
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, limit_for: LimitFor) -> None:
        self.app = app
        self.limit_for = limit_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.limit_for(scope)
        too_large = "The request body is larger than the allowed limit."

        declared = None
        for name, value in scope.get("headers", ()):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    await _send_error(
                        send,
                        400,
                        "MALFORMED_REQUEST",
                        "The Content-Length header is invalid.",
                        limit,
                    )
                    return
                if declared < 0:
                    await _send_error(
                        send,
                        400,
                        "MALFORMED_REQUEST",
                        "The Content-Length header is invalid.",
                        limit,
                    )
                    return
        if declared is not None and declared > limit:
            await _send_error(send, 413, "REQUEST_TOO_LARGE", too_large, limit)
            return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if started:
                raise
            await _send_error(send, 413, "REQUEST_TOO_LARGE", too_large, limit)

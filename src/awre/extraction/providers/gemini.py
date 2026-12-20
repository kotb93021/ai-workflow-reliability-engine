"""Gemini extraction adapter using the official google-genai SDK.

Structured output uses client.models.generate_content with
response_mime_type=application/json and response_json_schema. That method is
documented by the installed google-genai SDK and is present on
GenerateContentConfig in google-genai 3.12.0.

Live requests are impossible unless AWRE_ENABLE_LIVE_LLM is explicitly true.
The adapter does not fall back to the mock provider.
"""

from __future__ import annotations

from typing import Any

from awre.extraction.errors import (
    AuthenticationError,
    ConfigurationError,
    InvalidResponseError,
    PermissionDeniedError,
    RateLimitError,
    ServiceUnavailableError,
    TimeoutError_,
    UnknownProviderError,
    UnsupportedModelError,
)
from awre.extraction.provider import ProviderRequest, ProviderResponse, TokenUsage

MAX_DOCUMENT_CHARS = 20_000
DEFAULT_MAX_OUTPUT_TOKENS = 2048


class GeminiExtractionProvider:
    """Live or simulated Gemini adapter. Credentials are never logged."""

    name = "gemini"
    mode = "live"

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str | None,
        timeout_seconds: int,
        enable_live: bool,
        client: Any | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._timeout_seconds = timeout_seconds
        self._enable_live = enable_live
        self._client = client
        self._max_output_tokens = max_output_tokens

    def _require_live_configuration(self) -> None:
        if not self._enable_live:
            raise ConfigurationError("live Gemini execution is disabled")
        if self.model is None or self.model.strip() == "":
            raise ConfigurationError(
                "GEMINI_MODEL is required for live Gemini execution"
            )
        if self._client is None and (
            self._api_key is None or self._api_key.strip() == ""
        ):
            raise AuthenticationError("Gemini credentials are not configured")

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(
                timeout=self._timeout_seconds * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        return self._client

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self._require_live_configuration()
        if len(request.document_text) > MAX_DOCUMENT_CHARS:
            raise ConfigurationError(
                "document text exceeds the configured extraction limit"
            )

        client = self._get_client()
        try:
            response = client.models.generate_content(
                model=self.model,
                contents=request.user_prompt,
                config={
                    "system_instruction": request.system_instruction,
                    "response_mime_type": "application/json",
                    "response_json_schema": request.response_schema,
                    "max_output_tokens": request.max_output_tokens,
                    "tools": None,
                    "automatic_function_calling": {"disable": True},
                },
            )
        except Exception as exc:
            raise _map_sdk_error(exc) from exc

        return _parse_sdk_response(response, model=self.model)


def _map_sdk_error(exc: Exception) -> Exception:
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)

    if "timeout" in name or "timeout" in message:
        return TimeoutError_("Gemini request timed out")
    if code == 401 or "unauthenticated" in message or "api key" in message:
        return AuthenticationError("Gemini authentication failed")
    if code == 403 or "permission" in message:
        return PermissionDeniedError("Gemini permission denied")
    if code == 429 or "rate" in message and "limit" in message:
        return RateLimitError("Gemini rate limit exceeded")
    if code == 404 or "not found" in message or "unsupported model" in message:
        return UnsupportedModelError("Gemini model is unsupported")
    if code in {500, 502, 503, 504} or "unavailable" in message:
        return ServiceUnavailableError("Gemini service is unavailable")
    return UnknownProviderError("Gemini request failed")


def _parse_sdk_response(response: Any, *, model: str | None) -> ProviderResponse:
    feedback = getattr(response, "prompt_feedback", None)
    block_reason = (
        getattr(feedback, "block_reason", None) if feedback is not None else None
    )
    candidates = getattr(response, "candidates", None) or []
    finish_reason = ""
    if candidates:
        finish_reason = str(getattr(candidates[0], "finish_reason", "") or "")
    blocked = (
        bool(block_reason) or "SAFETY" in finish_reason or "BLOCK" in finish_reason
    )
    refused = blocked or "REFUSE" in finish_reason
    text = getattr(response, "text", None)
    if blocked or refused:
        return ProviderResponse(
            raw_text=text,
            provider_name="gemini",
            model=model,
            mode="live",
            usage=_usage_from_response(response),
            blocked=blocked,
            refused=refused,
            mock_generated=False,
            response_model_version=_model_version_from_response(response),
        )
    if text is None or str(text).strip() == "":
        raise InvalidResponseError("Gemini returned an empty response")
    return ProviderResponse(
        raw_text=str(text),
        provider_name="gemini",
        model=model,
        mode="live",
        usage=_usage_from_response(response),
        mock_generated=False,
        response_model_version=_model_version_from_response(response),
    )


def _model_version_from_response(response: Any) -> str | None:
    value = getattr(response, "model_version", None)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _usage_from_response(response: Any) -> TokenUsage | None:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return None
    prompt_tokens = getattr(usage, "prompt_token_count", None)
    output_tokens = getattr(usage, "candidates_token_count", None)
    total_tokens = getattr(usage, "total_token_count", None)
    if prompt_tokens is None and output_tokens is None and total_tokens is None:
        return None
    return TokenUsage(
        prompt_tokens=prompt_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    )

"""Extraction error categories.

Messages must not include credentials or raw provider payloads.
"""

from __future__ import annotations


class ExtractionError(Exception):
    """Base class for extraction failures."""

    category = "unknown_provider_failure"

    def __init__(self, message: str) -> None:
        super().__init__(message)


class AuthenticationError(ExtractionError):
    category = "authentication"


class PermissionDeniedError(ExtractionError):
    category = "permission"


class ConfigurationError(ExtractionError):
    category = "configuration"


class RateLimitError(ExtractionError):
    category = "rate_limit"


class TimeoutError_(ExtractionError):
    category = "timeout"


class ServiceUnavailableError(ExtractionError):
    category = "service_unavailable"


class InvalidResponseError(ExtractionError):
    category = "invalid_response"


class RefusedOrBlockedError(ExtractionError):
    category = "refused_or_blocked"


class UnsupportedModelError(ExtractionError):
    category = "unsupported_model"


class UnknownProviderError(ExtractionError):
    category = "unknown_provider_failure"

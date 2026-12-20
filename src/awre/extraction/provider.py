"""Provider-independent extraction interface.

The interface contains no Google SDK types.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from awre.schemas.document import DocumentKind


@dataclass(frozen=True)
class TokenUsage:
    """Provider-reported token usage. Absent when the provider does not report it."""

    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class ProviderRequest:
    kind: DocumentKind
    document_text: str
    prompt_version: str
    system_instruction: str
    user_prompt: str
    response_schema: dict[str, Any]
    max_output_tokens: int


@dataclass(frozen=True)
class ProviderResponse:
    raw_text: str | None
    provider_name: str
    model: str | None
    mode: str
    usage: TokenUsage | None = None
    blocked: bool = False
    refused: bool = False
    mock_generated: bool = False
    response_model_version: str | None = None


class ExtractionProvider(Protocol):
    """Minimal provider contract used by the extraction service."""

    name: str
    mode: str
    model: str | None

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Return a raw provider response or raise an ExtractionError."""

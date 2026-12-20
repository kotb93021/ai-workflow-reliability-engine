"""In-memory execution evidence for one extraction run."""

from __future__ import annotations

from dataclasses import dataclass

from awre.extraction.provider import TokenUsage


@dataclass(frozen=True)
class ExecutionEvidence:
    execution_id: str
    document_id: str
    content_sha256: str
    provider_name: str
    model: str | None
    mode: str
    prompt_version: str
    outcome: str
    error_category: str | None
    duration_ms: int
    token_usage: TokenUsage | None
    mock_generated: bool
    response_model_version: str | None = None

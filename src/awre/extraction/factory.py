"""Build the configured extraction provider.

Mock is the default. Live Gemini requires explicit configuration. Failures
do not fall back to mock.
"""

from __future__ import annotations

from awre.config import Settings, load_settings
from awre.extraction.errors import ConfigurationError
from awre.extraction.provider import ExtractionProvider
from awre.extraction.providers.gemini import GeminiExtractionProvider
from awre.extraction.providers.mock import MockExtractionProvider


def build_provider(
    settings: Settings | None = None,
    *,
    mock_scenario: str = "success",
    gemini_client: object | None = None,
) -> ExtractionProvider:
    resolved = load_settings() if settings is None else settings
    if resolved.provider == "mock":
        return MockExtractionProvider(scenario=mock_scenario)
    if resolved.provider == "gemini":
        return GeminiExtractionProvider(
            api_key=resolved.gemini_api_key,
            model=resolved.gemini_model,
            timeout_seconds=resolved.gemini_timeout_seconds,
            enable_live=resolved.enable_live_llm,
            client=gemini_client,
        )
    raise ConfigurationError("unsupported extraction provider")

"""Minimal local configuration loader.

Reads environment variables if present. Does not contact external services,
does not require credentials, and does not log secret values.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_MAX_FILE_BYTES = 1_048_576
DEFAULT_MAX_PDF_PAGES = 20
DEFAULT_PROVIDER = "mock"
DEFAULT_GEMINI_TIMEOUT_SECONDS = 30
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"


def _optional_env(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped == "":
        return None
    return stripped


def _optional_positive_int(name: str, default: int) -> int:
    raw = _optional_env(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _optional_bool(name: str, default: bool) -> bool:
    raw = _optional_env(name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in {"1", "true", "yes"}:
        return True
    if lowered in {"0", "false", "no"}:
        return False
    raise ValueError(f"{name} must be a boolean")


@dataclass(frozen=True)
class Settings:
    """Local settings. Secret values must never be printed by callers."""

    openai_api_key: str | None
    openai_model: str | None
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_pdf_pages: int = DEFAULT_MAX_PDF_PAGES
    provider: str = DEFAULT_PROVIDER
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    gemini_timeout_seconds: int = DEFAULT_GEMINI_TIMEOUT_SECONDS
    enable_live_llm: bool = False

    @property
    def openai_api_key_present(self) -> bool:
        return self.openai_api_key is not None

    @property
    def gemini_api_key_present(self) -> bool:
        return self.gemini_api_key is not None

    def __repr__(self) -> str:
        openai_state = "set" if self.openai_api_key_present else "unset"
        gemini_state = "set" if self.gemini_api_key_present else "unset"
        return (
            "Settings("
            f"openai_api_key={openai_state}, "
            f"openai_model={self.openai_model!r}, "
            f"max_file_bytes={self.max_file_bytes}, "
            f"max_pdf_pages={self.max_pdf_pages}, "
            f"provider={self.provider!r}, "
            f"gemini_api_key={gemini_state}, "
            f"gemini_model={self.gemini_model!r}, "
            f"gemini_timeout_seconds={self.gemini_timeout_seconds}, "
            f"enable_live_llm={self.enable_live_llm})"
        )


def load_settings() -> Settings:
    """Load settings from the process environment without requiring secrets."""

    provider = _optional_env("AWRE_PROVIDER") or DEFAULT_PROVIDER
    return Settings(
        openai_api_key=_optional_env("OPENAI_API_KEY"),
        openai_model=_optional_env("OPENAI_MODEL"),
        max_file_bytes=_optional_positive_int(
            "AWRE_MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES
        ),
        max_pdf_pages=_optional_positive_int(
            "AWRE_MAX_PDF_PAGES", DEFAULT_MAX_PDF_PAGES
        ),
        provider=provider,
        gemini_api_key=_optional_env("GEMINI_API_KEY"),
        gemini_model=_optional_env("GEMINI_MODEL"),
        gemini_timeout_seconds=_optional_positive_int(
            "GEMINI_TIMEOUT_SECONDS", DEFAULT_GEMINI_TIMEOUT_SECONDS
        ),
        enable_live_llm=_optional_bool("AWRE_ENABLE_LIVE_LLM", False),
    )

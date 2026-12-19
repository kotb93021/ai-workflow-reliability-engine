"""Minimal local configuration loader.

Reads environment variables if present. Does not contact external services,
does not require credentials, and does not log secret values.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _optional_env(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped == "":
        return None
    return stripped


@dataclass(frozen=True)
class Settings:
    """Local settings. Secret values must never be printed by callers."""

    openai_api_key: str | None
    openai_model: str | None

    @property
    def openai_api_key_present(self) -> bool:
        return self.openai_api_key is not None

    def __repr__(self) -> str:
        key_state = "set" if self.openai_api_key_present else "unset"
        return (
            "Settings("
            f"openai_api_key={key_state}, "
            f"openai_model={self.openai_model!r})"
        )


def load_settings() -> Settings:
    """Load settings from the process environment without requiring secrets."""

    return Settings(
        openai_api_key=_optional_env("OPENAI_API_KEY"),
        openai_model=_optional_env("OPENAI_MODEL"),
    )

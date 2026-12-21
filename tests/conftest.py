"""Shared test configuration.

The offline suite must be reproducible and must never go live. A developer's
local ``.env`` (which may contain a real API key) and shell variables are
therefore ignored for every test. Tests that exercise configuration loading
supply their own env file and variables explicitly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

CONFIG_VARIABLES = (
    "AWRE_ENV_FILE",
    "AWRE_PROVIDER",
    "AWRE_ENABLE_LIVE_LLM",
    "AWRE_MAX_FILE_BYTES",
    "AWRE_MAX_PDF_PAGES",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_TIMEOUT_SECONDS",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "AWRE_GENERATION_BUDGET",
    "AWRE_GENERATION_COUNTER_PATH",
)


@pytest.fixture(autouse=True)
def _isolated_offline_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    for name in CONFIG_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    absent = Path(tmp_path_factory.mktemp("no-dotenv")) / ".env"
    monkeypatch.setenv("AWRE_ENV_FILE", str(absent))

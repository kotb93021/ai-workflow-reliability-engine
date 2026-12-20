"""Local configuration loader (REQ-012, REQ-015).

Settings come from the process environment and an optional ignored local
``.env`` file. A non-blank process value wins over the ``.env`` value; a blank
or unset process value falls back to ``.env`` and then to the documented
default. Loading never mutates ``os.environ``, never contacts external
services, and never includes a value in an error message or ``repr``.

``.env`` location: ``AWRE_ENV_FILE`` if set in the process environment,
otherwise ``.env`` in the project root. The project root is derived from this
file's location, which is correct for a source checkout or editable install.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_FILE_BYTES = 1_048_576
DEFAULT_MAX_PDF_PAGES = 20
DEFAULT_PROVIDER = "mock"
DEFAULT_GEMINI_TIMEOUT_SECONDS = 30
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"

ENV_FILE_VARIABLE = "AWRE_ENV_FILE"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConfigError(ValueError):
    """Invalid local configuration. Messages never contain configuration values."""


def default_env_file() -> Path:
    """Return the ``.env`` path: ``AWRE_ENV_FILE`` if set, else project-root ``.env``."""

    override = os.environ.get(ENV_FILE_VARIABLE)
    if override is not None and override.strip() != "":
        return Path(override.strip())
    return PROJECT_ROOT / ".env"


def _parse_value(raw: str, *, line_number: int) -> str:
    value = raw.strip()
    if value == "":
        return ""
    quote = value[0]
    if quote in {'"', "'"}:
        closing = value.find(quote, 1)
        if closing == -1:
            raise ConfigError(f".env line {line_number}: unterminated quoted value")
        remainder = value[closing + 1 :].strip()
        if remainder != "" and not remainder.startswith("#"):
            raise ConfigError(
                f".env line {line_number}: unexpected text after quoted value"
            )
        return value[1:closing]
    comment = re.search(r"\s#", value)
    if comment is not None:
        value = value[: comment.start()]
    return value.strip()


def parse_dotenv(text: str) -> dict[str, str]:
    """Parse ``.env`` text strictly. Raises ``ConfigError`` without echoing values."""

    values: dict[str, str] = {}
    first_seen: dict[str, int] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if line == "" or line.startswith("#"):
            continue
        if line.startswith("export ") or line.startswith("export\t"):
            line = line[len("export") :].lstrip()
        if "=" not in line:
            raise ConfigError(f".env line {line_number}: expected KEY=VALUE")
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if _KEY_PATTERN.match(key) is None:
            raise ConfigError(f".env line {line_number}: invalid variable name")
        if key in values:
            raise ConfigError(
                f".env line {line_number}: duplicate {key} "
                f"(first defined on line {first_seen[key]})"
            )
        values[key] = _parse_value(raw_value, line_number=line_number)
        first_seen[key] = line_number
    return values


def read_dotenv(path: Path) -> dict[str, str]:
    """Read and parse a ``.env`` file. A missing file yields no values."""

    if not path.exists():
        return {}
    try:
        # utf-8-sig accepts the BOM written by Windows PowerShell 5 Out-File.
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read .env file ({type(exc).__name__})") from exc
    return parse_dotenv(text)


class _Source:
    """Process environment first (non-blank), then ``.env`` values."""

    def __init__(self, environ: Mapping[str, str], dotenv: Mapping[str, str]) -> None:
        self._environ = environ
        self._dotenv = dotenv

    def get(self, name: str) -> str | None:
        for mapping in (self._environ, self._dotenv):
            raw = mapping.get(name)
            if raw is None:
                continue
            stripped = raw.strip()
            if stripped != "":
                return stripped
        return None


def _optional_positive_int(source: _Source, name: str, default: int) -> int:
    raw = source.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _optional_bool(source: _Source, name: str, default: bool) -> bool:
    raw = source.get(name)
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

    __str__ = __repr__


#: Explicit settings for the current execution context (REQ-039). When set, ``load_settings()``
#: returns them without reading the process environment or any ``.env`` file. A context
#: variable is used instead of mutating ``os.environ`` so concurrent threads cannot affect one
#: another; each worker thread sets and clears its own value.
_SETTINGS_OVERRIDE: ContextVar[Settings | None] = ContextVar(
    "awre_settings_override", default=None
)


@contextmanager
def use_settings(settings: Settings) -> Iterator[None]:
    """Make ``load_settings()`` return ``settings`` in this context only, reading no file."""

    token = _SETTINGS_OVERRIDE.set(settings)
    try:
        yield
    finally:
        _SETTINGS_OVERRIDE.reset(token)


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from the process environment and the local ``.env`` file.

    ``env_file`` overrides the default location. A missing file is not an
    error. Malformed content raises ``ConfigError``. Secrets are not required.
    Inside ``use_settings(...)`` the explicit settings are returned instead and no file is
    read, unless a specific ``env_file`` is requested.
    """

    if env_file is None:
        override = _SETTINGS_OVERRIDE.get()
        if override is not None:
            return override
    path = default_env_file() if env_file is None else env_file
    source = _Source(os.environ, read_dotenv(path))
    return Settings(
        openai_api_key=source.get("OPENAI_API_KEY"),
        openai_model=source.get("OPENAI_MODEL"),
        max_file_bytes=_optional_positive_int(
            source, "AWRE_MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES
        ),
        max_pdf_pages=_optional_positive_int(
            source, "AWRE_MAX_PDF_PAGES", DEFAULT_MAX_PDF_PAGES
        ),
        provider=source.get("AWRE_PROVIDER") or DEFAULT_PROVIDER,
        gemini_api_key=source.get("GEMINI_API_KEY"),
        gemini_model=source.get("GEMINI_MODEL"),
        gemini_timeout_seconds=_optional_positive_int(
            source, "GEMINI_TIMEOUT_SECONDS", DEFAULT_GEMINI_TIMEOUT_SECONDS
        ),
        enable_live_llm=_optional_bool(source, "AWRE_ENABLE_LIVE_LLM", False),
    )

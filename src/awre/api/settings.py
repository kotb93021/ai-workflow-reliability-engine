"""Trusted server-side API settings (REQ-039, REQ-040, ADR-019).

Settings are fixed when the application starts. No HTTP request can change them: not the mode,
not the provider, not a limit. ``from_environment`` reads only the process environment. It never
reads a ``.env`` file; that is why the default offline mode can never touch credentials.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from awre.config import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_PDF_PAGES

ApiMode = Literal["offline", "gemini"]

DEFAULT_DATABASE_PATH = Path("runtime") / "awre-api.db"
DEFAULT_BUSY_TIMEOUT_MS = 5000
#: Room for the multipart framing of two files (boundaries, part headers). It is deliberately
#: small: the total body limit is two full-size files plus this allowance.
MULTIPART_OVERHEAD_BYTES = 16 * 1024
#: Limit for every request body that is not a document upload (a review decision is tiny JSON).
MAX_JSON_BODY_BYTES = 16 * 1024

VARIABLE_DATABASE = "AWRE_API_DATABASE_PATH"
VARIABLE_MODE = "AWRE_API_MODE"
VARIABLE_TEMP_ROOT = "AWRE_API_UPLOAD_TEMP_ROOT"
VARIABLE_MAX_FILE_BYTES = "AWRE_MAX_FILE_BYTES"
VARIABLE_MAX_PDF_PAGES = "AWRE_MAX_PDF_PAGES"


class ApiSettingsError(ValueError):
    """Invalid API configuration. Messages never contain configuration values."""


@dataclass(frozen=True)
class ApiSettings:
    database_path: Path
    mode: ApiMode = "offline"
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_pdf_pages: int = DEFAULT_MAX_PDF_PAGES
    upload_temp_root: Path | None = None
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS
    max_json_body_bytes: int = MAX_JSON_BODY_BYTES

    def __post_init__(self) -> None:
        if self.mode not in ("offline", "gemini"):
            raise ApiSettingsError("mode must be 'offline' or 'gemini'")
        for name, value in (
            ("max_file_bytes", self.max_file_bytes),
            ("max_pdf_pages", self.max_pdf_pages),
            ("busy_timeout_ms", self.busy_timeout_ms),
            ("max_json_body_bytes", self.max_json_body_bytes),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ApiSettingsError(f"{name} must be a positive integer")

    @property
    def max_upload_body_bytes(self) -> int:
        """Total body limit for a two-document upload."""

        return 2 * self.max_file_bytes + MULTIPART_OVERHEAD_BYTES

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> ApiSettings:
        """Read the process environment only. A ``.env`` file is never read here."""

        source = os.environ if environ is None else environ

        def text(name: str) -> str | None:
            raw = source.get(name)
            if raw is None or raw.strip() == "":
                return None
            return raw.strip()

        def positive(name: str, default: int) -> int:
            raw = text(name)
            if raw is None:
                return default
            try:
                value = int(raw)
            except ValueError as error:
                raise ApiSettingsError(f"{name} must be a positive integer") from error
            if value < 1:
                raise ApiSettingsError(f"{name} must be a positive integer")
            return value

        mode = text(VARIABLE_MODE) or "offline"
        if mode not in ("offline", "gemini"):
            raise ApiSettingsError(f"{VARIABLE_MODE} must be 'offline' or 'gemini'")
        database = text(VARIABLE_DATABASE)
        temp_root = text(VARIABLE_TEMP_ROOT)
        return cls(
            database_path=Path(database) if database else DEFAULT_DATABASE_PATH,
            mode=mode,  # type: ignore[arg-type]  # validated above
            max_file_bytes=positive(VARIABLE_MAX_FILE_BYTES, DEFAULT_MAX_FILE_BYTES),
            max_pdf_pages=positive(VARIABLE_MAX_PDF_PAGES, DEFAULT_MAX_PDF_PAGES),
            upload_temp_root=Path(temp_root) if temp_root else None,
        )

"""Explicit ingestion errors.

Error messages identify the failure class and filename only. They do not
include document contents.
"""

from __future__ import annotations


class IngestionError(Exception):
    """Base class for ingestion failures."""

    code = "ingestion_error"

    def __init__(self, message: str, *, filename: str | None = None) -> None:
        self.filename = filename
        super().__init__(message)


class MissingFileError(IngestionError):
    code = "missing_file"


class NotAFileError(IngestionError):
    code = "not_a_file"


class UnsupportedFormatError(IngestionError):
    code = "unsupported_format"


class EmptyFileError(IngestionError):
    code = "empty_file"


class FileTooLargeError(IngestionError):
    code = "file_too_large"


class InvalidUtf8Error(IngestionError):
    code = "invalid_utf8"


class MalformedPdfError(IngestionError):
    code = "malformed_pdf"


class EncryptedPdfError(IngestionError):
    code = "encrypted_pdf"


class NoExtractableTextError(IngestionError):
    code = "no_extractable_text"


class PageLimitExceededError(IngestionError):
    code = "page_limit_exceeded"

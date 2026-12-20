"""Text-based PDF extraction using pypdf.

This parser extracts page text only. It does not perform OCR, execute PDF
JavaScript, open attachments, follow external links, or reconstruct tables.
Offsets later refer to stored extracted text, not PDF coordinates.
"""

from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError, PyPdfError

from awre.ingestion.errors import (
    EncryptedPdfError,
    MalformedPdfError,
    NoExtractableTextError,
    PageLimitExceededError,
)

PAGE_SEPARATOR = "\n\n"


def extract_pdf_pages(
    data: bytes,
    *,
    filename: str,
    max_pages: int,
) -> list[str]:
    """Return extracted text for each page, numbered later by caller as 1..n."""

    try:
        reader = PdfReader(BytesIO(data), strict=True)
    except (PdfReadError, PyPdfError, OSError, ValueError) as exc:
        raise MalformedPdfError(
            "PDF is malformed or unreadable",
            filename=filename,
        ) from exc

    if reader.is_encrypted:
        try:
            decrypt_result = reader.decrypt("")
        except Exception as exc:  # pypdf may raise password or crypto errors
            raise EncryptedPdfError(
                "PDF is encrypted and requires a password",
                filename=filename,
            ) from exc
        if decrypt_result == 0:
            raise EncryptedPdfError(
                "PDF is encrypted and requires a password",
                filename=filename,
            )

    try:
        page_count = len(reader.pages)
    except (FileNotDecryptedError, PdfReadError, PyPdfError) as exc:
        raise EncryptedPdfError(
            "PDF is encrypted and requires a password",
            filename=filename,
        ) from exc

    if page_count > max_pages:
        raise PageLimitExceededError(
            f"PDF exceeds the configured page limit of {max_pages}",
            filename=filename,
        )

    pages: list[str] = []
    try:
        for page in reader.pages:
            extracted = page.extract_text()
            pages.append("" if extracted is None else extracted)
    except (FileNotDecryptedError, PdfReadError, PyPdfError) as exc:
        raise MalformedPdfError(
            "PDF is malformed or unreadable",
            filename=filename,
        ) from exc

    if all(page.strip() == "" for page in pages):
        raise NoExtractableTextError(
            "PDF contains no extractable text",
            filename=filename,
        )
    return pages


def join_pdf_pages(pages: list[str]) -> str:
    """Join page texts into the stored extracted-text string."""

    return PAGE_SEPARATOR.join(pages)

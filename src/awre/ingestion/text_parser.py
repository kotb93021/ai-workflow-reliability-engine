"""UTF-8 text extraction.

No normalization is applied. The stored extracted text is the decoded file
content. Embedded instructions remain inert source text.
"""

from __future__ import annotations

from awre.ingestion.errors import InvalidUtf8Error, NoExtractableTextError


def extract_txt(data: bytes, *, filename: str) -> str:
    """Decode UTF-8 bytes and preserve readable content."""

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidUtf8Error(
            "file is not valid UTF-8",
            filename=filename,
        ) from exc
    if text.strip() == "":
        raise NoExtractableTextError(
            "document contains no usable text",
            filename=filename,
        )
    return text

"""Local document loader.

Separates file validation, bounded reads, content hashing, text extraction,
and source-evidence helpers. Document contents are untrusted data.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from awre.config import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_PDF_PAGES, load_settings
from awre.ingestion.errors import (
    EmptyFileError,
    FileTooLargeError,
    MissingFileError,
    NoExtractableTextError,
    NotAFileError,
    UnsupportedFormatError,
)
from awre.ingestion.hashing import document_identity_hash
from awre.ingestion.pdf_parser import PAGE_SEPARATOR, extract_pdf_pages, join_pdf_pages
from awre.ingestion.text_parser import extract_txt
from awre.schemas.document import DocumentFormat, DocumentKind, DocumentMetadata
from awre.schemas.evidence import SourceEvidenceReference

SUPPORTED_EXTENSIONS = {
    ".txt": (DocumentFormat.TXT, "text/plain"),
    ".pdf": (DocumentFormat.PDF, "application/pdf"),
}


@dataclass(frozen=True)
class ExtractedPage:
    """One page of stored extracted text. Page numbers start at 1."""

    page_number: int
    text: str
    start_offset: int
    end_offset: int


@dataclass(frozen=True)
class IngestionResult:
    """Successful ingestion of one local document."""

    metadata: DocumentMetadata
    extracted_text: str
    pages: tuple[ExtractedPage, ...]


def _safe_filename(path: Path) -> str:
    name = path.name
    if name.strip() == "":
        return "unnamed"
    return name


def _read_bounded(path: Path, *, max_file_bytes: int, filename: str) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(max_file_bytes + 1)
    if len(data) > max_file_bytes:
        raise FileTooLargeError(
            f"file exceeds the configured size limit of {max_file_bytes} bytes",
            filename=filename,
        )
    if len(data) == 0:
        raise EmptyFileError("file is empty", filename=filename)
    return data


def _page_for_offset(pages: tuple[ExtractedPage, ...], offset: int) -> ExtractedPage:
    for page in pages:
        if page.start_offset <= offset < page.end_offset or (
            offset == page.end_offset == pages[-1].end_offset and page is pages[-1]
        ):
            return page
    return pages[-1]


def evidence_for_quote(result: IngestionResult, quote: str) -> SourceEvidenceReference:
    """Build a source evidence reference for an exact quote in stored text.

    Offsets refer to ``result.extracted_text``. This helper does not infer
    semantic field locations.
    """

    if quote == "":
        raise ValueError("quote must be a non-empty string")
    start = result.extracted_text.find(quote)
    if start < 0:
        raise ValueError("quote was not found in stored extracted text")
    end = start + len(quote)
    page = _page_for_offset(result.pages, start)
    line_number = result.extracted_text.count("\n", 0, start) + 1
    return SourceEvidenceReference(
        document_id=result.metadata.document_id,
        quote=quote,
        start_offset=start,
        end_offset=end,
        locator=f"page {page.page_number} line {line_number}",
    )


def ingest_document(
    path: str | Path,
    *,
    kind: DocumentKind = DocumentKind.UNKNOWN,
    synthetic: bool = True,
    max_file_bytes: int | None = None,
    max_pdf_pages: int | None = None,
) -> IngestionResult:
    """Validate, hash, and extract readable text from a local file."""

    settings = load_settings()
    size_limit = settings.max_file_bytes if max_file_bytes is None else max_file_bytes
    page_limit = settings.max_pdf_pages if max_pdf_pages is None else max_pdf_pages
    file_path = Path(path)
    filename = _safe_filename(file_path)

    if not file_path.exists():
        raise MissingFileError("file does not exist", filename=filename)
    if not file_path.is_file():
        raise NotAFileError("path is not a file", filename=filename)

    extension = file_path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(
            "unsupported file extension",
            filename=filename,
        )

    document_format, media_type = SUPPORTED_EXTENSIONS[extension]
    data = _read_bounded(file_path, max_file_bytes=size_limit, filename=filename)
    content_sha256 = document_identity_hash(data=data, filename=filename)

    if document_format is DocumentFormat.TXT:
        extracted_text = extract_txt(data, filename=filename)
        pages = (
            ExtractedPage(
                page_number=1,
                text=extracted_text,
                start_offset=0,
                end_offset=len(extracted_text),
            ),
        )
        page_count = 1
    else:
        page_texts = extract_pdf_pages(
            data,
            filename=filename,
            max_pages=page_limit,
        )
        extracted_text = join_pdf_pages(page_texts)
        built_pages: list[ExtractedPage] = []
        cursor = 0
        for index, page_text in enumerate(page_texts, start=1):
            start = cursor
            end = start + len(page_text)
            built_pages.append(
                ExtractedPage(
                    page_number=index,
                    text=page_text,
                    start_offset=start,
                    end_offset=end,
                )
            )
            cursor = end + (len(PAGE_SEPARATOR) if index < len(page_texts) else 0)
        pages = tuple(built_pages)
        page_count = len(page_texts)
        if extracted_text.strip() == "":
            raise NoExtractableTextError(
                "document contains no usable text",
                filename=filename,
            )

    metadata = DocumentMetadata(
        document_id=content_sha256,
        kind=kind,
        source_filename=filename,
        media_type=media_type,
        content_sha256=content_sha256,
        byte_length=len(data),
        synthetic=synthetic,
        document_format=document_format,
        page_count=page_count,
    )
    return IngestionResult(
        metadata=metadata,
        extracted_text=extracted_text,
        pages=pages,
    )

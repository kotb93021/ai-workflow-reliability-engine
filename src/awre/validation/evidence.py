"""Independent location of untrusted candidate quotes.

Model quotes, page references, and offsets are untrusted. Offsets are
derived from stored extracted text. Evidence from another document cannot
verify the current document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from awre.ingestion.loader import ExtractedPage, IngestionResult
from awre.validation.models import LocatedEvidence, SourceSpan
from awre.validation.normalization import (
    match_with_limited_whitespace,
    numeric_token_boundaries_ok,
)

_PAGE_LOCATOR_RE = re.compile(r"candidate page (\d+)")


class LocationStatus(str, Enum):
    LOCATED = "located"
    NOT_FOUND = "not_found"
    PAGE_NOT_FOUND = "page_not_found"
    PAGE_MISMATCH = "page_mismatch"
    AMBIGUOUS = "ambiguous"
    UNMAPPED = "unmapped"
    DOCUMENT_MISMATCH = "document_mismatch"


@dataclass(frozen=True)
class QuoteOccurrence:
    start_offset: int
    end_offset: int
    page_number: int
    original_quote: str
    match_kind: str


@dataclass(frozen=True)
class LocationResult:
    status: LocationStatus
    occurrences: tuple[QuoteOccurrence, ...]
    located: LocatedEvidence | None
    reason_code: str
    explanation: str


def claimed_page_from_locator(locator: str | None) -> int | None:
    if locator is None:
        return None
    match = _PAGE_LOCATOR_RE.search(locator)
    if match is None:
        return None
    return int(match.group(1))


def page_for_offset(pages: tuple[ExtractedPage, ...], offset: int) -> ExtractedPage:
    for page in pages:
        if page.start_offset <= offset < page.end_offset:
            return page
        if offset == page.end_offset == pages[-1].end_offset and page is pages[-1]:
            return page
    return pages[-1]


def _exact_occurrences(text: str, quote: str) -> list[QuoteOccurrence]:
    found: list[QuoteOccurrence] = []
    start = 0
    while True:
        index = text.find(quote, start)
        if index < 0:
            break
        end = index + len(quote)
        if numeric_token_boundaries_ok(text, index, end):
            found.append(
                QuoteOccurrence(
                    start_offset=index,
                    end_offset=end,
                    page_number=0,
                    original_quote=text[index:end],
                    match_kind="exact",
                )
            )
        start = index + 1
    return found


def _whitespace_occurrences(text: str, quote: str) -> list[QuoteOccurrence] | None:
    found: list[QuoteOccurrence] = []
    unmapped = False
    for start in range(len(text)):
        end = match_with_limited_whitespace(text, start, quote)
        if end is None:
            continue
        if not numeric_token_boundaries_ok(text, start, end):
            continue
        original = text[start:end]
        if original == "":
            unmapped = True
            continue
        found.append(
            QuoteOccurrence(
                start_offset=start,
                end_offset=end,
                page_number=0,
                original_quote=original,
                match_kind="normalized_whitespace",
            )
        )
    if found:
        return found
    if unmapped:
        return None
    return found


def _with_pages(
    occurrences: list[QuoteOccurrence],
    pages: tuple[ExtractedPage, ...],
) -> list[QuoteOccurrence]:
    located: list[QuoteOccurrence] = []
    for item in occurrences:
        page = page_for_offset(pages, item.start_offset)
        located.append(
            QuoteOccurrence(
                start_offset=item.start_offset,
                end_offset=item.end_offset,
                page_number=page.page_number,
                original_quote=item.original_quote,
                match_kind=item.match_kind,
            )
        )
    return located


def locate_quote(
    ingested: IngestionResult,
    quote: str,
    *,
    claimed_page: int | None,
    evidence_document_id: str | None,
) -> LocationResult:
    """Locate a candidate quote in the stored extracted text of ``ingested``."""

    if (
        evidence_document_id is not None
        and evidence_document_id != ingested.metadata.document_id
    ):
        return LocationResult(
            status=LocationStatus.DOCUMENT_MISMATCH,
            occurrences=(),
            located=None,
            reason_code="EVIDENCE_DOCUMENT_MISMATCH",
            explanation="evidence document identity does not match the ingested document",
        )
    if quote.strip() == "":
        return LocationResult(
            status=LocationStatus.NOT_FOUND,
            occurrences=(),
            located=None,
            reason_code="EVIDENCE_QUOTE_NOT_FOUND",
            explanation="candidate quote is empty",
        )

    page_count = len(ingested.pages)
    if claimed_page is not None and (claimed_page < 1 or claimed_page > page_count):
        return LocationResult(
            status=LocationStatus.PAGE_NOT_FOUND,
            occurrences=(),
            located=None,
            reason_code="EVIDENCE_PAGE_NOT_FOUND",
            explanation="claimed evidence page does not exist in the ingested document",
        )

    exact = _with_pages(
        _exact_occurrences(ingested.extracted_text, quote), ingested.pages
    )
    match_kind = "exact"
    occurrences = exact
    if not occurrences:
        normalized = _whitespace_occurrences(ingested.extracted_text, quote)
        if normalized is None:
            return LocationResult(
                status=LocationStatus.UNMAPPED,
                occurrences=(),
                located=None,
                reason_code="EVIDENCE_SPAN_UNMAPPED",
                explanation="normalized match could not be mapped back to original text",
            )
        occurrences = _with_pages(normalized, ingested.pages)
        match_kind = "normalized_whitespace"

    if not occurrences:
        substring_hit = quote in ingested.extracted_text
        reason = (
            "NUMERIC_SUBSTRING_INSUFFICIENT"
            if substring_hit
            else "EVIDENCE_QUOTE_NOT_FOUND"
        )
        explanation = (
            "quote appears only as a numeric substring and does not identify a complete source token"
            if substring_hit
            else "candidate quote was not found in stored extracted text"
        )
        return LocationResult(
            status=LocationStatus.NOT_FOUND,
            occurrences=(),
            located=None,
            reason_code=reason,
            explanation=explanation,
        )

    if claimed_page is not None:
        on_claimed = [item for item in occurrences if item.page_number == claimed_page]
        if not on_claimed:
            return LocationResult(
                status=LocationStatus.PAGE_MISMATCH,
                occurrences=tuple(occurrences),
                located=None,
                reason_code="EVIDENCE_PAGE_MISMATCH",
                explanation="quote exists on a different page than the claimed evidence page",
            )
        occurrences = on_claimed

    if len(occurrences) > 1:
        return LocationResult(
            status=LocationStatus.AMBIGUOUS,
            occurrences=tuple(occurrences),
            located=None,
            reason_code="REPEATED_AMBIGUOUS_EVIDENCE",
            explanation="quote occurs more than once and meaning is not unique",
        )

    chosen = occurrences[0]
    span = SourceSpan(
        start_offset=chosen.start_offset,
        end_offset=chosen.end_offset,
        page_number=chosen.page_number,
        original_quote=chosen.original_quote,
    )
    located = LocatedEvidence(
        document_id=ingested.metadata.document_id,
        content_sha256=ingested.metadata.content_sha256,
        page_number=chosen.page_number,
        span=span,
        original_quote=chosen.original_quote,
        match_kind=match_kind,
    )
    return LocationResult(
        status=LocationStatus.LOCATED,
        occurrences=(chosen,),
        located=located,
        reason_code="EVIDENCE_LOCATED",
        explanation="quote independently located in stored extracted text",
    )

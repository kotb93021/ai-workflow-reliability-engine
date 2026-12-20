"""Limited source normalization and independent money parsing.

Whitespace normalization may collapse runs of spaces, tabs, and newlines.
It must not change numeric meaning, decimal separators, currency, identifiers,
negation, or field labels.

Source money parsing is independent of provider-response money parsing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

_WS_RE = re.compile(r"\s+")
_SUPPORTED_AMOUNT_RE = re.compile(
    r"^(?:(?P<ccy_prefix>[A-Z]{3})\s+)?"
    r"(?P<number>(?:[1-9]\d{0,2}(?:,\d{3})+|[0-9]+)(?:\.[0-9]+)?)"
    r"(?:\s+(?P<ccy_suffix>[A-Z]{3}))?$"
)
_AMBIGUOUS_MONEY_RE = re.compile(
    r"(?:"
    r"\d+\.\d{3},\d+"  # 1.250,00
    r"|\d+,\d{1,2}(?!\d)"  # 1,25 or 1,2
    r"|[$€£¥]"
    r"|\d+\.\d+\.\d+"
    r")"
)
_CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$")


class MoneyParseStatus(str, Enum):
    PARSED = "parsed"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class SourceMoneyParse:
    status: MoneyParseStatus
    amount: Decimal | None
    currency_code: str | None
    original: str
    reason: str


def collapse_whitespace(value: str) -> str:
    """Collapse whitespace runs without changing non-whitespace characters."""

    return _WS_RE.sub(" ", value).strip()


def is_whitespace(char: str) -> bool:
    return char in {" ", "\t", "\r", "\n"}


def match_with_limited_whitespace(source: str, start: int, quote: str) -> int | None:
    """Match ``quote`` at ``start``, allowing only whitespace-run differences.

    Returns the exclusive end offset in ``source`` when the match maps back
    to original characters. Returns ``None`` when no such mapping exists.
    """

    source_index = start
    quote_index = 0
    while quote_index < len(quote):
        if is_whitespace(quote[quote_index]):
            if source_index >= len(source) or not is_whitespace(source[source_index]):
                return None
            while quote_index < len(quote) and is_whitespace(quote[quote_index]):
                quote_index += 1
            while source_index < len(source) and is_whitespace(source[source_index]):
                source_index += 1
            continue
        if source_index >= len(source) or source[source_index] != quote[quote_index]:
            return None
        source_index += 1
        quote_index += 1
    return source_index


def numeric_token_boundaries_ok(text: str, start: int, end: int) -> bool:
    """Reject matches that sit inside a longer numeric token."""

    if start > 0 and text[start - 1].isdigit() and text[start].isdigit():
        return False
    if end < len(text) and text[end - 1].isdigit() and text[end].isdigit():
        return False
    return True


def parse_source_money(raw: str) -> SourceMoneyParse:
    """Parse a source amount using documented formats only.

    Supported:
    - ``1250``, ``1250.00``
    - US-style thousands separators with groups of three: ``1,250``, ``1,250.00``
    - an explicit ISO currency code prefix or suffix: ``USD 1,250.00``

    Ambiguous or unsupported examples include European separators, bare
    currency symbols, and malformed grouping. Currencies are not converted.
    """

    original = raw
    text = collapse_whitespace(raw)
    if text == "":
        return SourceMoneyParse(
            status=MoneyParseStatus.UNSUPPORTED,
            amount=None,
            currency_code=None,
            original=original,
            reason="empty source amount",
        )
    if _AMBIGUOUS_MONEY_RE.search(text):
        return SourceMoneyParse(
            status=MoneyParseStatus.AMBIGUOUS,
            amount=None,
            currency_code=None,
            original=original,
            reason="ambiguous or unsupported monetary formatting",
        )
    match = _SUPPORTED_AMOUNT_RE.fullmatch(text)
    if match is None:
        return SourceMoneyParse(
            status=MoneyParseStatus.UNSUPPORTED,
            amount=None,
            currency_code=None,
            original=original,
            reason="unsupported source amount format",
        )
    prefix = match.group("ccy_prefix")
    suffix = match.group("ccy_suffix")
    if prefix and suffix and prefix != suffix:
        return SourceMoneyParse(
            status=MoneyParseStatus.AMBIGUOUS,
            amount=None,
            currency_code=None,
            original=original,
            reason="conflicting currency codes in the amount",
        )
    currency = prefix or suffix
    number = match.group("number").replace(",", "")
    return SourceMoneyParse(
        status=MoneyParseStatus.PARSED,
        amount=Decimal(number),
        currency_code=currency,
        original=original,
        reason="supported source amount format",
    )


def parse_source_currency(raw: str) -> str | None:
    text = collapse_whitespace(raw)
    if _CURRENCY_CODE_RE.fullmatch(text):
        return text
    return None


def money_values_equal(left: Decimal, right: Decimal) -> bool:
    return left == right

"""Independent checks for source normalization and money parsing."""

from __future__ import annotations

from decimal import Decimal

from awre.validation.normalization import (
    MoneyParseStatus,
    collapse_whitespace,
    match_with_limited_whitespace,
    numeric_token_boundaries_ok,
    parse_source_money,
)


def test_whitespace_normalization_does_not_change_digits_or_labels() -> None:
    assert collapse_whitespace("Total Amount:  1250.00") == "Total Amount: 1250.00"
    assert collapse_whitespace("INV-2001") == "INV-2001"
    assert "1250.00" in collapse_whitespace("Total Amount:  1250.00")


def test_limited_whitespace_match_maps_back_to_original_span() -> None:
    source = "Total Amount:  1250.00"
    end = match_with_limited_whitespace(source, 0, "Total Amount: 1250.00")
    assert end == len(source)
    assert source[0:end] == source


def test_numeric_substring_is_not_a_complete_token() -> None:
    text = "Total Amount: 5000.00"
    start = text.index("500")
    assert numeric_token_boundaries_ok(text, start, start + 3) is False


def test_supported_thousands_separator_parses_to_decimal() -> None:
    parsed = parse_source_money("1,250.00")
    assert parsed.status is MoneyParseStatus.PARSED
    assert parsed.amount == Decimal("1250.00")


def test_ambiguous_european_format_is_not_parsed() -> None:
    parsed = parse_source_money("1.250,00")
    assert parsed.status is MoneyParseStatus.AMBIGUOUS
    assert parsed.amount is None


def test_bare_currency_symbol_is_not_treated_as_iso_code() -> None:
    parsed = parse_source_money("$1250.00")
    assert parsed.status is MoneyParseStatus.AMBIGUOUS
    assert parsed.currency_code is None

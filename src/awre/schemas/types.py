"""Strict scalar types used by AWRE schemas.

Malformed values are rejected. Values are not silently coerced into valid data.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BeforeValidator

_MONEY_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_NONEMPTY_RE = re.compile(r"\S")


def parse_money(value: Any) -> Decimal:
    """Accept Decimal, int, or a canonical decimal string. Reject float and junk."""

    if isinstance(value, bool) or value is None:
        raise ValueError("monetary value must be a Decimal, int, or decimal string")
    if isinstance(value, float):
        raise ValueError("float is not accepted for monetary values")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("monetary value must be finite")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        if not _MONEY_RE.fullmatch(value):
            raise ValueError("malformed monetary string")
        return Decimal(value)
    raise ValueError("unsupported monetary type")


def parse_iso_date(value: Any) -> date:
    """Accept datetime.date or YYYY-MM-DD. Reject other types and invalid dates."""

    if isinstance(value, datetime):
        raise ValueError("datetime is not accepted; use a calendar date")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        if not _DATE_RE.fullmatch(value):
            raise ValueError("malformed date string")
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("invalid calendar date") from exc
    raise ValueError("date must be a date or YYYY-MM-DD string")


def parse_currency(value: Any) -> str:
    """Accept a three-letter uppercase currency code only."""

    if not isinstance(value, str):
        raise ValueError("currency must be a string")
    if not _CURRENCY_RE.fullmatch(value):
        raise ValueError("currency must be a three-letter uppercase code")
    return value


def parse_sha256(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("sha256 must be a string")
    if not _SHA256_RE.fullmatch(value):
        raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
    return value


def parse_nonempty_str(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("value must be a string")
    if not _NONEMPTY_RE.search(value):
        raise ValueError("value must be a non-empty string")
    return value


Money = Annotated[Decimal, BeforeValidator(parse_money)]
IsoDate = Annotated[date, BeforeValidator(parse_iso_date)]
CurrencyCode = Annotated[str, BeforeValidator(parse_currency)]
Sha256Hex = Annotated[str, BeforeValidator(parse_sha256)]
NonEmptyStr = Annotated[str, BeforeValidator(parse_nonempty_str)]

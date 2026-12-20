"""Provider money conversion.

Provider responses carry money as decimal strings. Conversion happens only
after local validation. Binary floating point is rejected.
"""

from __future__ import annotations

from decimal import Decimal

from awre.schemas.types import parse_money


def parse_provider_money(value: object) -> Decimal:
    """Validate a provider money value and return Decimal."""

    if not isinstance(value, str):
        raise ValueError("provider money must be a decimal string")
    return parse_money(value)
